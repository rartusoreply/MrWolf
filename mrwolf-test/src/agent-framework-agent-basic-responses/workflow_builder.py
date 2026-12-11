"""
MrWolfv2 - Multi-Agent Workflow

Orchestratore:
- MrWolfv2

Agenti specializzati:
- Analyst
- DocumentWriter
- TechWriter
- TestEngineer

Analyst dispone di tre strumenti:
- cerca_documentazione_standard
- salva_specifica_funzionale
- verificaEsistenzaFile

Versione prompt AS IS: 6.25
"""

import os
from pathlib import Path

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework.orchestrations import HandoffBuilder

from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from mrwolf_analyst_tools import AnalystToolRuntime


load_dotenv()

PROMPTS = Path(__file__).parent / "prompts"

MAX_USER_MESSAGES = 200


def load_prompt(file: str) -> str:
    """Carica le istruzioni comuni e quelle dello specialista."""

    common = (PROMPTS / "common.md").read_text(
        encoding="utf-8"
    )

    own = (PROMPTS / file).read_text(
        encoding="utf-8"
    )

    return common + "\n\n---\n\n" + own


def _stop(messages) -> bool:
    """Condizione di terminazione del workflow."""

    users = sum(
        1
        for m in messages
        if getattr(m.role, "value", m.role) == "user"
    )

    return users >= MAX_USER_MESSAGES


def build_workflow():

    model_name = (
        os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME")
        or os.getenv("FOUNDRY_MODEL_NAME")
    )

    if not model_name:
        raise RuntimeError(
            "Imposta AZURE_AI_MODEL_DEPLOYMENT_NAME "
            "oppure FOUNDRY_MODEL_NAME"
        )

    client = FoundryChatClient(
        project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        model=model_name,
        credential=DefaultAzureCredential(),
    )

    # ==========================================
    # STRUMENTI ANALYST
    # ==========================================

    analyst_runtime = AnalystToolRuntime.from_env()

    analyst_tools = analyst_runtime.analyst_tools()

    # ==========================================
    # CREAZIONE AGENTI
    # ==========================================

    def make(
        name: str,
        file: str,
        description: str,
        tools=None,
    ) -> Agent:

        return Agent(
            client=client,
            name=name,
            description=description,
            instructions=load_prompt(file),
            tools=tools or [],
            require_per_service_call_history_persistence=True,
            default_options={"store": False},
        )

    # Orchestratore: nessuno strumento operativo

    orch = make(
        "MrWolfv2",
        "mrwolfv2.md",
        "Orchestratore: mostra il menu e passa la mano "
        "all'agente specializzato.",
    )

    # Analyst: tre strumenti OpenAPI

    analyst = make(
        "Analyst",
        "analyst.md",
        "Analisi funzionale, chiarimenti, requisiti, "
        "approvazione e salvataggio della specifica.",
        tools=analyst_tools,
    )

    # Altri specialisti: invariati

    doc_writer = make(
        "DocumentWriter",
        "document_writer.md",
        "Crea la specifica funzionale per il cliente.",
    )

    tech_writer = make(
        "TechWriter",
        "tech_writer.md",
        "Gestisce la richiesta di implementazione.",
    )

    test_engineer = make(
        "TestEngineer",
        "test_engineer.md",
        "Crea il piano di Unit Test.",
    )

    # ==========================================
    # WORKFLOW MULTI-AGENTE
    # ==========================================

    specialists = [
        analyst,
        doc_writer,
        tech_writer,
        test_engineer,
    ]

    builder = (
        HandoffBuilder(
            name="MrWolfv2",
            participants=[orch, *specialists],
            termination_condition=_stop,
        )
        .with_start_agent(orch)
        .add_handoff(orch, specialists)
    )

    # Ogni specialista puo' tornare all'orchestratore

    for specialist in specialists:
        builder = builder.add_handoff(
            specialist,
            [orch],
        )

    # Mantiene il comportamento multi-turno gia' verificato

    builder = builder.enable_return_to_previous()

    workflow = builder.build()

    return workflow