from __future__ import annotations

import json
from typing import Final

from .models import Case

VIEW_MAX_CHARS: Final = 12_000
AGENT_VIEWS: Final = (
    "coordinatore",
    "analyst",
    "solution_designer",
    "document_writer",
    "tech_writer",
    "test_engineer",
)


class UnknownAgentViewError(ValueError):
    def __init__(self, agente: str) -> None:
        super().__init__(f"Vista non definita per l'agente: {agente}.")
        self.agente = agente


class CaseViewTooLargeError(ValueError):
    def __init__(self, actual_chars: int, max_chars: int) -> None:
        super().__init__(
            f"La vista del Caso misura {actual_chars} caratteri; "
            f"il limite è {max_chars}."
        )
        self.actual_chars = actual_chars
        self.max_chars = max_chars


def get_vista(case: Case, agente: str) -> dict[str, object]:
    if agente not in AGENT_VIEWS:
        raise UnknownAgentViewError(agente)

    data = case.model_dump(mode="json", exclude={"contatori"})
    if agente == "coordinatore":
        view = _coordinator_view(case, data)
    else:
        view = _specialist_view(data, agente)

    view["omessi"] = []
    _fit_view_budget(view)
    return view


def _coordinator_view(case: Case, data: dict[str, object]) -> dict[str, object]:
    view = {
        field: data[field]
        for field in (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "agente_attivo",
            "in_attesa_di",
            "casi_collegati",
            "revision",
        )
    }

    requirements = case.requisiti
    questions = case.domande
    requirement_states = (
        "BOZZA",
        "CONFERMATO",
        "MODIFICATO_DAL_CLIENTE",
        "ANNULLATO",
        "FUORI_SCOPE",
    )
    question_states = ("APERTA", "RISPOSTA", "RINVIATA", "CHIUSA")
    recipients = ("CONSULENTE", "CLIENTE")

    selected_requirements = {
        solution.requisito
        for solution in case.soluzioni
        if solution.scelta.strip()
    }
    relevant_requirements = {requirement.id for requirement in requirements}
    selected_count = len(selected_requirements & relevant_requirements)

    view.update(
        {
            "requisiti_per_stato": {
                state: sum(requirement.stato == state for requirement in requirements)
                for state in requirement_states
            },
            "domande_per_stato": {
                state: sum(question.stato == state for question in questions)
                for state in question_states
            },
            "domande_per_destinatario": {
                recipient: sum(question.per == recipient for question in questions)
                for recipient in recipients
            },
            "domande_bloccanti_aperte": sum(
                question.bloccante
                and question.stato not in {"RISPOSTA", "CHIUSA"}
                for question in questions
            ),
            "documenti": [
                {
                    "tipo": document.tipo,
                    "stato": document.stato,
                    "versione_corrente": document.versione_corrente,
                    "link": document.link,
                }
                for document in case.documenti
            ],
            "test_per_esito": _test_counts_by_latest_outcome(case),
            "requisiti_con_soluzione_scelta": selected_count,
            "requisiti_senza_soluzione": len(requirements) - selected_count,
        }
    )
    return view


def _test_counts_by_latest_outcome(case: Case) -> dict[str, int]:
    outcomes = ("DA_ESEGUIRE", "SUPERATO", "FALLITO")
    counts = {outcome: 0 for outcome in outcomes}
    for test_case in case.test:
        outcome = (
            test_case.esecuzioni[-1].esito
            if test_case.esecuzioni
            else "DA_ESEGUIRE"
        )
        counts[outcome] += 1
    return counts


def _specialist_view(data: dict[str, object], agente: str) -> dict[str, object]:
    fields = {
        "analyst": (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "in_attesa_di",
            "casi_collegati",
            "revision",
            "fonti",
            "requisiti",
            "domande",
            "decisioni",
        ),
        "solution_designer": (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "in_attesa_di",
            "revision",
            "fonti",
            "requisiti",
            "domande",
            "decisioni",
            "soluzioni",
        ),
        "document_writer": (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "revision",
            "fonti",
            "requisiti",
            "domande",
            "decisioni",
            "soluzioni",
            "documenti",
        ),
        "tech_writer": (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "revision",
            "requisiti",
            "decisioni",
            "soluzioni",
            "documenti",
            "test",
        ),
        "test_engineer": (
            "id",
            "tipo",
            "cliente",
            "team",
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "revision",
            "fonti",
            "requisiti",
            "domande",
            "soluzioni",
            "documenti",
            "test",
        ),
    }
    view = {field: data[field] for field in fields[agente]}

    if agente == "analyst":
        requirements = view["requisiti"]
        assert isinstance(requirements, list)
        annulled = [
            requirement
            for requirement in requirements
            if requirement["stato"] == "ANNULLATO"
        ]
        view["requisiti"] = [
            requirement
            for requirement in requirements
            if requirement["stato"] != "ANNULLATO"
        ]
        view["requisiti_annullati"] = len(annulled)

    for extension in ("problema", "migrazione", "sicurezza"):
        value = data.get(extension)
        if value is not None:
            view[extension] = value
    return view


def _fit_view_budget(view: dict[str, object]) -> None:
    if _serialized_size(view) <= VIEW_MAX_CHARS:
        return

    _reduce_confirmed_requirement_scenarios(view)
    if _serialized_size(view) <= VIEW_MAX_CHARS:
        return

    _reduce_source_summaries(view)
    if _serialized_size(view) <= VIEW_MAX_CHARS:
        return

    _reduce_test_executions(view)
    actual = _serialized_size(view)
    if actual > VIEW_MAX_CHARS:
        raise CaseViewTooLargeError(actual, VIEW_MAX_CHARS)


def _reduce_confirmed_requirement_scenarios(view: dict[str, object]) -> None:
    requirements = view.get("requisiti")
    if not isinstance(requirements, list):
        return
    omitted: list[dict[str, object]] = []
    for requirement in requirements:
        if requirement.get("stato") != "CONFERMATO":
            continue
        scenarios = requirement.get("scenari")
        if not isinstance(scenarios, list) or not scenarios:
            continue
        requirement["scenari"] = {"conteggio": len(scenarios)}
        omitted.append(
            {
                "tipo": "scenari",
                "requisito_id": requirement["id"],
                "elementi_ridotti": len(scenarios),
            }
        )
    _append_omissions(view, omitted)


def _reduce_source_summaries(view: dict[str, object]) -> None:
    sources = view.get("fonti")
    if not isinstance(sources, list):
        return
    omitted: list[dict[str, object]] = []
    for source in sources:
        summary = source.get("sintesi")
        if not isinstance(summary, str) or len(summary) <= 200:
            continue
        source["sintesi"] = summary[:200]
        omitted.append(
            {
                "tipo": "sintesi_fonte",
                "fonte_id": source["id"],
                "caratteri_omessi": len(summary) - 200,
            }
        )
    _append_omissions(view, omitted)


def _reduce_test_executions(view: dict[str, object]) -> None:
    tests = view.get("test")
    if not isinstance(tests, list):
        return
    omitted: list[dict[str, object]] = []
    for test_case in tests:
        executions = test_case.get("esecuzioni")
        if not isinstance(executions, list) or len(executions) <= 1:
            continue
        removed = len(executions) - 1
        test_case["esecuzioni"] = executions[-1:]
        omitted.append(
            {
                "tipo": "esecuzioni_test",
                "test_id": test_case["id"],
                "elementi_ridotti": removed,
            }
        )
    _append_omissions(view, omitted)


def _append_omissions(
    view: dict[str, object], omissions: list[dict[str, object]]
) -> None:
    if not omissions:
        return
    current = view["omessi"]
    assert isinstance(current, list)
    current.extend(omissions)


def _serialized_size(view: dict[str, object]) -> int:
    return len(
        json.dumps(
            view,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    )
