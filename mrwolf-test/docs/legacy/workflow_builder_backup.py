"""Workflow di handoff a stella: MrWolfv2 (orchestratore) <-> specialisti.

Versione senza tool: serve a verificare l'handoff in Agent Inspector.
I nove strumenti OpenAPI vengono collegati in un passo successivo.
"""
import os
from pathlib import Path

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework.orchestrations import HandoffBuilder
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

load_dotenv()

PROMPTS = Path(__file__).parent / "prompts"
MAX_USER_MESSAGES = 200  # il default del framework (10) e' troppo basso per un'analisi lunga


def load_prompt(file: str) -> str:
    """Istruzioni = common.md + file dell'agente (come da README)."""
    common = (PROMPTS / "common.md").read_text(encoding="utf-8")
    own = (PROMPTS / file).read_text(encoding="utf-8")
    return common + "\n\n---\n\n" + own


def _stop(messages) -> bool:
    users = sum(1 for m in messages if getattr(m.role, "value", m.role) == "user")
    return users >= MAX_USER_MESSAGES


def build_workflow():
    model_name = os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME") or os.getenv("FOUNDRY_MODEL_NAME")
    if not model_name:
        raise RuntimeError("Imposta AZURE_AI_MODEL_DEPLOYMENT_NAME (o FOUNDRY_MODEL_NAME) nel .env")

    client = FoundryChatClient(
        project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        model=model_name,
        credential=DefaultAzureCredential(),
    )

    def make(name: str, file: str, description: str) -> Agent:
        return Agent(
            client=client,
            name=name,
            description=description,
            instructions=load_prompt(file),
            # Richiesto da HandoffBuilder.build() su tutti i partecipanti.
            require_per_service_call_history_persistence=True,
            # Come nel template: la cronologia la gestisce l'hosting.
            default_options={"store": False},
        )

    orch = make("MrWolfv2", "mrwolfv2.md", "Orchestratore: mostra il menu e passa la mano all'agente giusto.")
    analyst = make("Analyst", "analyst.md", "Analisi di una specifica funzionale, fino al salvataggio.")
    doc_writer = make("DocumentWriter", "document_writer.md", "Crea la specifica per il cliente (Word).")
    tech_writer = make("TechWriter", "tech_writer.md", "Richiedi implementazione: Planner, copia file, notifica.")
    test_engineer = make("TestEngineer", "test_engineer.md", "Crea il piano di unit test (solo UDE).")

    specialists = [analyst, doc_writer, tech_writer, test_engineer]

    builder = (
        HandoffBuilder(
            name="MrWolfv2",
            participants=[orch, *specialists],
            termination_condition=_stop,
        )
        .with_start_agent(orch)
        .add_handoff(orch, specialists)
    )
    for s in specialists:  # topologia a stella: ogni specialista puo' tornare solo all'orchestratore
        builder = builder.add_handoff(s, [orch])

    # La risposta dell'utente torna all'agente che ha parlato per ultimo (es. Analyst),
    # non all'orchestratore.
    builder = builder.enable_return_to_previous()

    return builder.build()
