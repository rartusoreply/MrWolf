from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from mrwolf_case.models import (
    Case,
    CaseTest,
    Document,
    Question,
    Requirement,
    Scenario,
    Solution,
    Source,
    TestExecution as Execution,
)
from mrwolf_case.repository import (
    CaseAlreadyExistsError,
    CaseRevisionConflictError,
    InMemoryCaseRepository,
    InvalidCaseCommitError,
)
from mrwolf_case.service import (
    BlockingQuestionApprovalError,
    BlockingQuestionCannotBeDeferredError,
    CaseIdSequenceExhaustedError,
    CaseService,
    InvalidMutationError,
    InvalidStateTransitionError,
    MissingChangeReasonError,
)
from mrwolf_case.views import (
    AGENT_VIEWS,
    VIEW_MAX_CHARS,
    CaseViewTooLargeError,
    get_vista,
)


def _run(awaitable):
    return asyncio.run(awaitable)


def _case_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "id": "IRPLAST-CR045",
        "tipo": "CR",
        "cliente": "IRPLAST",
        "team": "BU1",
        "titolo": "Gestione ordini",
        "responsabile": "Consulente",
        "stato": "APERTO",
        "in_attesa_di": "NESSUNO",
        "creato_il": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "aggiornato_il": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "revision": 1,
    }
    data.update(overrides)
    return data


def _source_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "tipo": "email",
        "riferimento": "https://example.test/source",
        "sintesi": "Richiesta del cliente",
        "data": date(2026, 1, 1),
    }
    data.update(overrides)
    return data


def _requirement_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "titolo": "Validare ordini",
        "testo": "Gli ordini devono essere validati.",
        "criteri_accettazione": [],
        "stato": "BOZZA",
        "fonti": [],
        "revisione": 1,
        "nodo": "REQ-001",
        "padre": None,
        "livello": 1,
        "origine": "INTERVIEW",
        "provenienza": "UTENTE",
        "scenari": [],
    }
    data.update(overrides)
    return data


def _question_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "testo": "Quale causale deve essere usata?",
        "per": "CLIENTE",
        "requisiti_collegati": [],
        "bloccante": False,
        "stato": "APERTA",
        "risposta": None,
        "data_risposta": None,
    }
    data.update(overrides)
    return data


def _open_case(
    *,
    case_data: dict[str, object] | None = None,
    clock=None,
) -> tuple[CaseService, InMemoryCaseRepository, Case]:
    repository = InMemoryCaseRepository()
    service = CaseService(repository, clock=clock)
    case = _run(service.apri_caso(Case.model_validate(case_data or _case_data()), chi="Consulente"))
    return service, repository, case


def _advance_case(service: CaseService, case: Case, states: list[str]) -> Case:
    for state in states:
        case = _run(
            service.aggiorna_testata(
                case.id,
                {"stato": state},
                expected_revision=case.revision,
                chi="Consulente",
                motivo="Transizione di test",
            )
        )
    return case


def _small_ten_requirement_case() -> Case:
    requirements = [
        Requirement.model_validate(
            _requirement_data(
                id=f"R-{index:03d}",
                nodo=f"REQ-{index:03d}",
                titolo=f"Requisito {index}",
                stato="CONFERMATO",
                criteri_accettazione=["Criterio verificabile"],
            )
        )
        for index in range(1, 11)
    ]
    return Case.model_validate(_case_data(requisiti=requirements))


def test_open_case_and_every_change_increment_revision_and_write_one_event() -> None:
    service, repository, opened = _open_case()

    updated = _run(
        service.aggiorna_testata(
            opened.id,
            {"titolo": "Nuovo titolo"},
            expected_revision=opened.revision,
            chi="Consulente",
            motivo="Aggiornamento concordato",
        )
    )
    events = _run(repository.list_events(opened.id))

    assert opened.revision == 1
    assert updated.revision == 2
    assert len(events) == 2
    assert events[-1].revision == 2
    assert events[-1].prima == {"titolo": "Gestione ordini"}
    assert events[-1].dopo == {"titolo": "Nuovo titolo"}
    assert events[-1].motivo == "Aggiornamento concordato"


def test_no_op_does_not_increment_revision_or_write_an_event() -> None:
    service, repository, opened = _open_case()

    unchanged = _run(
        service.aggiorna_testata(
            opened.id,
            {"titolo": opened.titolo},
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )

    assert unchanged.revision == opened.revision
    assert len(_run(repository.list_events(opened.id))) == opened.revision


def test_case_opening_normalizes_timestamps_to_utc() -> None:
    offset = timezone(timedelta(hours=2))
    clock = lambda: datetime(2026, 1, 2, 12, 30, tzinfo=offset)
    service, repository, opened = _open_case(clock=clock)
    event = _run(repository.list_events(opened.id))[0]

    assert opened.creato_il == datetime(2026, 1, 2, 10, 30, tzinfo=timezone.utc)
    assert opened.aggiornato_il == opened.creato_il
    assert event.quando.utcoffset() == timedelta(0)


def test_open_case_must_start_in_aperto_and_case_cannot_be_opened_twice() -> None:
    repository = InMemoryCaseRepository()
    service = CaseService(repository)
    advanced = Case.model_validate(_case_data(stato="REQUISITI"))

    with pytest.raises(InvalidStateTransitionError):
        _run(service.apri_caso(advanced, chi="Consulente"))

    opened = _run(service.apri_caso(Case.model_validate(_case_data()), chi="Consulente"))
    with pytest.raises(CaseAlreadyExistsError):
        _run(service.apri_caso(Case.model_validate(_case_data()), chi="Consulente"))
    assert _run(service.leggi_caso(opened.id)).revision == 1


def test_changes_require_a_reason_and_actor() -> None:
    service, _, opened = _open_case()
    with pytest.raises(MissingChangeReasonError):
        _run(
            service.aggiorna_testata(
                opened.id,
                {"titolo": "Altro"},
                expected_revision=opened.revision,
                chi="Consulente",
            )
        )

    with pytest.raises(InvalidMutationError):
        _run(
            service.aggiorna_testata(
                opened.id,
                {"titolo": "Altro"},
                expected_revision=opened.revision,
                chi=" ",
                motivo="Motivo",
            )
        )


def test_stale_revision_conflict_is_atomic_for_case_and_event_history() -> None:
    service, repository, opened = _open_case()
    first = _run(
        service.aggiorna_testata(
            opened.id,
            {"titolo": "Primo aggiornamento"},
            expected_revision=1,
            chi="Consulente",
            motivo="Motivo",
        )
    )

    with pytest.raises(CaseRevisionConflictError):
        _run(
            service.aggiorna_testata(
                opened.id,
                {"titolo": "Aggiornamento concorrente"},
                expected_revision=1,
                chi="Consulente",
                motivo="Motivo",
            )
        )

    current = _run(service.leggi_caso(opened.id))
    assert current.revision == first.revision == 2
    assert current.titolo == "Primo aggiornamento"
    assert len(_run(repository.list_events(opened.id))) == 2


def test_repository_rejects_invalid_event_commit_without_partial_writes() -> None:
    service, repository, opened = _open_case()
    candidate = opened.model_copy(
        update={"revision": 2, "titolo": "Non salvato"},
        deep=True,
    )
    event = _run(repository.list_events(opened.id))[0].model_copy(
        update={"revision": 3},
        deep=True,
    )

    with pytest.raises(InvalidCaseCommitError):
        _run(repository.commit(candidate, [event], expected_revision=1))

    assert _run(service.leggi_caso(opened.id)).titolo == opened.titolo
    assert len(_run(repository.list_events(opened.id))) == 1


@pytest.mark.parametrize(
    ("case_type", "from_state", "to_state"),
    [
        ("CR", "APERTO", "REQUISITI"),
        ("PROBLEMA", "APERTO", "IN_ANALISI"),
        ("MIGRAZIONE", "APERTO", "IN_CORSO"),
        ("SICUREZZA", "APERTO", "IN_CORSO"),
        ("CR", "REVISIONE_CLIENTE", "SPECIFICA"),
        ("CR", "APPROVATO", "REVISIONE_CLIENTE"),
    ],
)
def test_valid_case_transitions(
    case_type: str, from_state: str, to_state: str
) -> None:
    data = _case_data(tipo=case_type)
    if from_state == "APPROVATO":
        data["documenti"] = [
            Document(
                tipo="SPECIFICA",
                versione_corrente=1,
                stato="APPROVATA",
                link="https://example.test/spec",
            )
        ]
    service, _, opened = _open_case(case_data=data)
    paths = {
        "REVISIONE_CLIENTE": [
            "REQUISITI",
            "SOLUZIONE",
            "SPECIFICA",
            "REVISIONE_CLIENTE",
        ],
        "APPROVATO": [
            "REQUISITI",
            "SOLUZIONE",
            "SPECIFICA",
            "REVISIONE_CLIENTE",
            "APPROVATO",
        ],
    }
    if from_state != "APERTO":
        opened = _advance_case(service, opened, paths[from_state])

    updated = _run(
        service.aggiorna_testata(
            opened.id,
            {"stato": to_state},
            expected_revision=opened.revision,
            chi="Consulente",
            motivo="Transizione autorizzata",
        )
    )

    assert updated.stato == to_state
    assert updated.revision == opened.revision + 1


@pytest.mark.parametrize(
    ("case_type", "from_state", "to_state"),
    [
        ("CR", "APERTO", "SOLUZIONE"),
        ("PROBLEMA", "APERTO", "CHIUSO"),
        ("MIGRAZIONE", "APERTO", "IN_VERIFICA"),
        ("SICUREZZA", "IN_CORSO", "APERTO"),
    ],
)
def test_invalid_case_transitions_write_no_event(
    case_type: str, from_state: str, to_state: str
) -> None:
    service, repository, opened = _open_case(case_data=_case_data(tipo=case_type))
    if from_state != "APERTO":
        opened = _advance_case(service, opened, [from_state])

    with pytest.raises(InvalidStateTransitionError):
        _run(
            service.aggiorna_testata(
                opened.id,
                {"stato": to_state},
                expected_revision=opened.revision,
                chi="Consulente",
                motivo="Motivo",
            )
        )

    assert _run(service.leggi_caso(opened.id)).revision == opened.revision
    assert len(_run(repository.list_events(opened.id))) == opened.revision


def test_case_approval_requires_an_approved_specification() -> None:
    service, repository, opened = _open_case()
    opened = _advance_case(
        service,
        opened,
        ["REQUISITI", "SOLUZIONE", "SPECIFICA", "REVISIONE_CLIENTE"],
    )

    with pytest.raises(InvalidStateTransitionError, match="SPECIFICA APPROVATA"):
        _run(
            service.aggiorna_testata(
                opened.id,
                {"stato": "APPROVATO"},
                expected_revision=opened.revision,
                chi="Consulente",
                motivo="Approvazione",
            )
        )

    assert len(_run(repository.list_events(opened.id))) == 5


def test_blocking_question_cannot_be_deferred_or_approve_specification() -> None:
    question = Question.model_validate(
        {
            "id": "D-001",
            **_question_data(bloccante=True),
        }
    )
    service, repository, opened = _open_case(
        case_data=_case_data(domande=[question])
    )
    deferred_payload = _question_data(stato="RINVIATA", bloccante=True)

    with pytest.raises(BlockingQuestionCannotBeDeferredError):
        _run(
            service.salva_domanda(
                opened.id,
                deferred_payload,
                expected_revision=opened.revision,
                chi="Consulente",
            )
        )

    current = _run(
        service.collega_documento(
            opened.id,
            "SPECIFICA",
            "https://example.test/spec",
            "BOZZA",
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.crea_snapshot_documento(
            opened.id,
            "SPECIFICA",
            "INVIATA_CLIENTE",
            "Invio al cliente",
            expected_revision=current.revision,
            chi="Consulente",
            motivo="Invio",
        )
    )

    with pytest.raises(BlockingQuestionApprovalError):
        _run(
            service.crea_snapshot_documento(
                opened.id,
                "SPECIFICA",
                "APPROVATA",
                "Approvazione",
                expected_revision=current.revision,
                chi="Consulente",
                motivo="Approvazione",
            )
        )

    assert _run(service.leggi_caso(opened.id)).revision == current.revision
    assert len(_run(repository.list_events(opened.id))) == 3


def test_non_specification_document_cannot_be_sent_to_client() -> None:
    service, repository, opened = _open_case()
    linked = _run(
        service.collega_documento(
            opened.id,
            "PIANO_TEST",
            "https://example.test/test-plan",
            "BOZZA",
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )

    with pytest.raises(InvalidStateTransitionError):
        _run(
            service.crea_snapshot_documento(
                opened.id,
                "PIANO_TEST",
                "INVIATA_CLIENTE",
                "Invio non ammesso",
                expected_revision=linked.revision,
                chi="Consulente",
                motivo="Motivo",
            )
        )
    assert len(_run(repository.list_events(opened.id))) == 2


def test_document_snapshot_only_accepts_milestone_states_and_delivered_is_terminal() -> None:
    service, repository, opened = _open_case()
    linked = _run(
        service.collega_documento(
            opened.id,
            "SPECIFICA",
            "https://example.test/spec",
            "BOZZA",
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    with pytest.raises(InvalidStateTransitionError):
        _run(
            service.crea_snapshot_documento(
                opened.id,
                "SPECIFICA",
                "BOZZA",
                "Stato non milestone",
                expected_revision=linked.revision,
                chi="Consulente",
                motivo="Motivo",
            )
        )

    sent = _run(
        service.crea_snapshot_documento(
            opened.id,
            "SPECIFICA",
            "INVIATA_CLIENTE",
            "Invio",
            expected_revision=linked.revision,
            chi="Consulente",
            motivo="Invio",
        )
    )
    reviewed = _run(
        service.collega_documento(
            opened.id,
            "SPECIFICA",
            "https://example.test/spec-v2",
            "IN_REVISIONE",
            expected_revision=sent.revision,
            chi="Consulente",
            motivo="Ricevuti commenti",
        )
    )
    resubmitted = _run(
        service.crea_snapshot_documento(
            opened.id,
            "SPECIFICA",
            "INVIATA_CLIENTE",
            "Invio aggiornato",
            expected_revision=reviewed.revision,
            chi="Consulente",
            motivo="Invio",
        )
    )
    approved = _run(
        service.crea_snapshot_documento(
            opened.id,
            "SPECIFICA",
            "APPROVATA",
            "Approvazione",
            expected_revision=resubmitted.revision,
            chi="Consulente",
            motivo="Approvazione",
        )
    )
    delivered = _run(
        service.crea_snapshot_documento(
            opened.id,
            "SPECIFICA",
            "CONSEGNATA_SVILUPPO",
            "Consegna",
            expected_revision=approved.revision,
            chi="Consulente",
            motivo="Consegna",
        )
    )
    with pytest.raises(InvalidStateTransitionError, match="terminale"):
        _run(
            service.collega_documento(
                opened.id,
                "SPECIFICA",
                "https://example.test/changed",
                "CONSEGNATA_SVILUPPO",
                expected_revision=delivered.revision,
                chi="Consulente",
                motivo="Modifica vietata",
            )
        )
    assert len(_run(repository.list_events(opened.id))) == 7


def test_approved_specification_returns_to_review_only_during_client_review() -> None:
    approved_document = Document(
        tipo="SPECIFICA",
        versione_corrente=1,
        stato="APPROVATA",
        link="https://example.test/spec",
    )
    service, _, opened = _open_case(
        case_data=_case_data(documenti=[approved_document])
    )
    with pytest.raises(InvalidStateTransitionError, match="REVISIONE_CLIENTE"):
        _run(
            service.collega_documento(
                opened.id,
                "SPECIFICA",
                "https://example.test/spec-v2",
                "IN_REVISIONE",
                expected_revision=opened.revision,
                chi="Consulente",
                motivo="Commenti ricevuti",
            )
        )

    service, _, opened = _open_case(
        case_data=_case_data(documenti=[approved_document])
    )
    opened = _advance_case(
        service,
        opened,
        ["REQUISITI", "SOLUZIONE", "SPECIFICA", "REVISIONE_CLIENTE"],
    )
    updated = _run(
        service.collega_documento(
            opened.id,
            "SPECIFICA",
            "https://example.test/spec-v2",
            "IN_REVISIONE",
            expected_revision=opened.revision,
            chi="Consulente",
            motivo="Commenti ricevuti",
        )
    )
    assert updated.documenti[0].stato == "IN_REVISIONE"


def test_ids_are_progressive_per_case_and_not_reused_after_annulment() -> None:
    service, _, case = _open_case()
    current = _run(
        service.salva_fonte(
            case.id,
            _source_data(),
            expected_revision=case.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.salva_requisito(
            case.id,
            _requirement_data(),
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.salva_requisito(
            case.id,
            {"stato": "ANNULLATO"},
            id="R-001",
            expected_revision=current.revision,
            chi="Consulente",
            motivo="Requisito non più richiesto",
        )
    )
    current = _run(
        service.salva_requisito(
            case.id,
            _requirement_data(nodo="REQ-002"),
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.salva_domanda(
            case.id,
            _question_data(),
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.registra_decisione(
            case.id,
            {
                "testo": "Usare causale standard",
                "deciso_da": "Cliente",
                "motivazione": "Coerenza operativa",
            },
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.salva_test(
            case.id,
            {
                "requisito": "R-002",
                "tipo": "POSITIVO",
                "risultato_atteso": "Ordine accettato",
                "dati": {},
            },
            expected_revision=current.revision,
            chi="Consulente",
        )
    )

    assert [source.id for source in current.fonti] == ["F-001"]
    assert [requirement.id for requirement in current.requisiti] == ["R-001", "R-002"]
    assert [question.id for question in current.domande] == ["D-001"]
    assert [decision.id for decision in current.decisioni] == ["DEC-001"]
    assert [test_case.id for test_case in current.test] == ["T-001"]
    assert current.contatori == {"F": 1, "R": 2, "D": 1, "DEC": 1, "T": 1}


def test_counter_recovers_from_existing_ids_and_fails_at_999_without_consuming_id() -> None:
    existing_source = Source(
        id="F-009",
        **_source_data(),
    )
    service, _, case = _open_case(case_data=_case_data(fonti=[existing_source]))
    current = _run(
        service.salva_fonte(
            case.id,
            _source_data(),
            expected_revision=case.revision,
            chi="Consulente",
        )
    )
    assert current.fonti[-1].id == "F-010"

    existing_requirements = [
        Requirement.model_validate(
            _requirement_data(
                id=f"R-{index:03d}",
                nodo=f"REQ-{index:03d}",
            )
        )
        for index in range(1, 1000)
    ]
    at_limit = _case_data(
        id="IRPLAST-CR999",
        requisiti=existing_requirements,
    )
    exhausted_service, exhausted_repository, exhausted = _open_case(case_data=at_limit)
    with pytest.raises(CaseIdSequenceExhaustedError):
        _run(
            exhausted_service.salva_requisito(
                exhausted.id,
                _requirement_data(),
                expected_revision=exhausted.revision,
                chi="Consulente",
            )
        )
    assert _run(exhausted_service.leggi_caso(exhausted.id)).revision == exhausted.revision
    assert len(_run(exhausted_repository.list_events(exhausted.id))) == 1


def test_failed_validation_does_not_consume_a_counter() -> None:
    service, _, opened = _open_case()
    with pytest.raises(ValidationError):
        _run(
            service.salva_fonte(
                opened.id,
                _source_data(data="not-a-date"),
                expected_revision=opened.revision,
                chi="Consulente",
            )
        )
    saved = _run(
        service.salva_fonte(
            opened.id,
            _source_data(),
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    assert saved.fonti[0].id == "F-001"


def test_saving_solutions_tests_and_executions_records_each_change() -> None:
    service, repository, opened = _open_case()
    current = _run(
        service.salva_requisito(
            opened.id,
            _requirement_data(
                stato="CONFERMATO",
                criteri_accettazione=["Ordine valido"],
                origine="DERIVATO_CONFERMATO",
            ),
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    with pytest.raises(MissingChangeReasonError):
        _run(
            service.salva_requisito(
                opened.id,
                {"testo": "Testo aggiornato"},
                id="R-001",
                expected_revision=current.revision,
                chi="Consulente",
            )
        )
    current = _run(
        service.salva_requisito(
            opened.id,
            {"testo": "Testo aggiornato"},
            id="R-001",
            expected_revision=current.revision,
            chi="Consulente",
            motivo="Confermato dal cliente",
        )
    )
    current = _run(
        service.salva_soluzione(
            opened.id,
            {
                "requisito": "R-001",
                "scelta": "Configurazione standard",
                "decisione": "DEC-001",
            },
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.salva_test(
            opened.id,
            {
                "requisito": "R-001",
                "tipo": "POSITIVO",
                "risultato_atteso": "Ordine accettato",
                "dati": {},
            },
            expected_revision=current.revision,
            chi="Consulente",
        )
    )
    current = _run(
        service.registra_esecuzione_test(
            opened.id,
            "T-001",
            {
                "data": date(2026, 1, 2),
                "ambiente": "UAT",
                "esito": "SUPERATO",
                "evidenze": ["Esecuzione registrata"],
                "eseguito_da": "QA",
            },
            expected_revision=current.revision,
            chi="Consulente",
            motivo="Test completato",
        )
    )

    events = _run(repository.list_events(opened.id))
    assert current.revision == 6
    assert [event.azione for event in events] == [
        "apri_caso",
        "salva_requisito",
        "salva_requisito",
        "salva_soluzione",
        "salva_test",
        "registra_esecuzione_test",
    ]
    assert events[2].motivo == "Confermato dal cliente"
    assert set(events[-1].prima) == {"esecuzioni"}
    assert set(events[-1].dopo) == {"esecuzioni"}
    assert current.test[0].esecuzioni[0].esito == "SUPERATO"


def test_nonblocking_question_can_be_deferred() -> None:
    service, _, opened = _open_case()

    saved = _run(
        service.salva_domanda(
            opened.id,
            _question_data(stato="RINVIATA", bloccante=False),
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    assert saved.domande[0].stato == "RINVIATA"


def test_concurrent_allocations_commit_once_and_loser_does_not_consume_id() -> None:
    async def scenario() -> None:
        repository = InMemoryCaseRepository()
        service = CaseService(repository)
        case = await service.apri_caso(Case.model_validate(_case_data()), chi="Consulente")
        results = await asyncio.gather(
            service.salva_fonte(
                case.id,
                _source_data(),
                expected_revision=1,
                chi="Consulente",
            ),
            service.salva_fonte(
                case.id,
                _source_data(sintesi="Seconda richiesta"),
                expected_revision=1,
                chi="Consulente",
            ),
            return_exceptions=True,
        )
        assert sum(not isinstance(result, Exception) for result in results) == 1
        assert sum(isinstance(result, CaseRevisionConflictError) for result in results) == 1

        current = await service.salva_fonte(
            case.id,
            _source_data(sintesi="Retry dopo conflitto"),
            expected_revision=2,
            chi="Consulente",
        )
        assert [source.id for source in current.fonti] == ["F-001", "F-002"]
        assert len(await repository.list_events(case.id)) == 3

    _run(scenario())


def test_answering_question_records_answer_and_utc_timestamp() -> None:
    offset = timezone(timedelta(hours=-5))
    clock = lambda: datetime(2026, 1, 2, 7, 0, tzinfo=offset)
    service, _, opened = _open_case(clock=clock)
    current = _run(
        service.salva_domanda(
            opened.id,
            _question_data(),
            expected_revision=opened.revision,
            chi="Consulente",
        )
    )
    answered = _run(
        service.rispondi_domanda(
            opened.id,
            "D-001",
            "Usare la causale standard.",
            expected_revision=current.revision,
            chi="Consulente",
            motivo="Confermato dal cliente",
        )
    )
    assert answered.domande[0].stato == "RISPOSTA"
    assert answered.domande[0].data_risposta == datetime(
        2026, 1, 2, 12, 0, tzinfo=timezone.utc
    )


def test_history_is_append_only_and_filters_future_revisions() -> None:
    service, _, opened = _open_case()
    changed = _run(
        service.aggiorna_testata(
            opened.id,
            {"prossimo_passo": "Raccogliere dettagli"},
            expected_revision=opened.revision,
            chi="Consulente",
            motivo="Pianificazione",
        )
    )
    history = _run(service.storico(opened.id))
    assert [event.revision for event in history] == [1, changed.revision]


def test_coordinator_view_contains_only_header_and_aggregates() -> None:
    case = _small_ten_requirement_case()
    view = get_vista(case, "coordinatore")

    assert view["requisiti_per_stato"]["CONFERMATO"] == 10
    assert "requisiti" not in view
    assert "storico" not in view
    assert "eventi" not in view
    assert "contatori" not in view


def test_views_have_the_exact_top_level_fields_for_each_agent() -> None:
    case = _small_ten_requirement_case()
    expected_fields = {
        "coordinatore": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "agente_attivo", "in_attesa_di", "casi_collegati",
            "revision", "requisiti_per_stato", "domande_per_stato",
            "domande_per_destinatario", "domande_bloccanti_aperte", "documenti",
            "test_per_esito", "requisiti_con_soluzione_scelta",
            "requisiti_senza_soluzione", "omessi",
        },
        "analyst": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "in_attesa_di", "casi_collegati", "revision",
            "fonti", "requisiti", "requisiti_annullati", "domande", "decisioni",
            "omessi",
        },
        "solution_designer": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "in_attesa_di", "revision", "fonti", "requisiti",
            "domande", "decisioni", "soluzioni", "omessi",
        },
        "document_writer": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "revision", "fonti", "requisiti", "domande",
            "decisioni", "soluzioni", "documenti", "omessi",
        },
        "tech_writer": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "revision", "requisiti", "decisioni", "soluzioni",
            "documenti", "test", "omessi",
        },
        "test_engineer": {
            "id", "tipo", "cliente", "team", "titolo", "responsabile", "stato",
            "prossimo_passo", "revision", "fonti", "requisiti", "domande",
            "soluzioni", "documenti", "test", "omessi",
        },
    }

    for agent, fields in expected_fields.items():
        assert set(get_vista(case, agent)) == fields


def test_coordinator_counts_latest_test_outcomes_and_nonempty_solution_choices() -> None:
    case = Case.model_validate(
        _case_data(
            requisiti=_small_ten_requirement_case().requisiti,
            test=[
                CaseTest(
                    id="T-001",
                    requisito="R-001",
                    tipo="POSITIVO",
                    risultato_atteso="OK",
                    dati={},
                    esecuzioni=[
                        Execution(
                            data=date(2026, 1, 1),
                            ambiente="TEST",
                            esito="SUPERATO",
                            eseguito_da="QA",
                        )
                    ],
                ),
                CaseTest(
                    id="T-002",
                    requisito="R-002",
                    tipo="ERRORE",
                    risultato_atteso="Errore atteso",
                    dati={},
                    esecuzioni=[
                        Execution(
                            data=date(2026, 1, 1),
                            ambiente="TEST",
                            esito="SUPERATO",
                            eseguito_da="QA",
                        ),
                        Execution(
                            data=date(2026, 1, 2),
                            ambiente="TEST",
                            esito="FALLITO",
                            eseguito_da="QA",
                        ),
                    ],
                ),
                CaseTest(
                    id="T-003",
                    requisito="R-003",
                    tipo="LIMITE",
                    risultato_atteso="OK",
                    dati={},
                ),
            ],
            soluzioni=[
                Solution(
                    requisito="R-001",
                    scelta=" Configurazione ",
                    decisione="DEC-001",
                ),
                Solution(
                    requisito="R-002",
                    scelta=" ",
                    decisione="DEC-002",
                ),
            ],
        )
    )

    view = get_vista(case, "coordinatore")
    assert view["test_per_esito"] == {
        "DA_ESEGUIRE": 1,
        "SUPERATO": 1,
        "FALLITO": 1,
    }
    assert view["requisiti_con_soluzione_scelta"] == 1
    assert view["requisiti_senza_soluzione"] == 9


def test_analyst_view_excludes_annulled_requirements_and_never_exposes_history() -> None:
    case = Case.model_validate(
        _case_data(
            requisiti=[
                Requirement.model_validate(
                    _requirement_data(id="R-001", nodo="REQ-001")
                ),
                Requirement.model_validate(
                    _requirement_data(
                        id="R-002", nodo="REQ-002", stato="ANNULLATO"
                    )
                ),
            ]
        )
    )
    view = get_vista(case, "analyst")

    assert [requirement["id"] for requirement in view["requisiti"]] == ["R-001"]
    assert view["requisiti_annullati"] == 1
    assert "storico" not in view
    assert "eventi" not in view
    assert "contatori" not in view


def test_all_agent_views_fit_limit_for_ten_requirements_and_are_json_serializable() -> None:
    case = _small_ten_requirement_case()

    for agent in AGENT_VIEWS:
        view = get_vista(case, agent)
        serialized = json.dumps(
            view,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        assert len(serialized) <= VIEW_MAX_CHARS
        json.loads(serialized)
        assert "storico" not in view
        assert "eventi" not in view


def test_view_reductions_are_ordered_reported_and_measured_in_characters() -> None:
    requirements = []
    for index in range(1, 11):
        requirement_id = f"R-{index:03d}"
        requirements.append(
            Requirement.model_validate(
                _requirement_data(
                    id=requirement_id,
                    nodo=f"REQ-{index:03d}",
                    titolo=f"Requisito {index}",
                    testo="T" * 500,
                    stato="CONFERMATO",
                    criteri_accettazione=["C" * 100],
                    scenari=[
                        Scenario(
                            id=f"{requirement_id}-SM",
                            tipo="HAPPY",
                            nome="Scenario valido",
                            given="G" * 200,
                            when="W" * 200,
                            then="H" * 200,
                        )
                    ],
                )
            )
        )
    sources = [
        Source(
            id=f"F-{index:03d}",
            tipo="documento",
            riferimento=f"ref-{index}",
            sintesi="S" * 1500,
            data=date(2026, 1, 1),
        )
        for index in range(1, 5)
    ]
    executions = [
        Execution(
            data=date(2026, 1, index),
            ambiente="TEST",
            esito="SUPERATO",
            evidenze=["E" * 1000] if index < 3 else [],
            eseguito_da="Tester",
        )
        for index in range(1, 4)
    ]
    tests = [
        CaseTest(
            id=f"T-{index:03d}",
            requisito=f"R-{index:03d}",
            tipo="POSITIVO",
            risultato_atteso="R" * 50,
            dati={"payload": "D" * 100},
            esecuzioni=executions,
        )
        for index in range(1, 4)
    ]
    case = Case.model_validate(
        _case_data(requisiti=requirements, fonti=sources, test=tests)
    )

    view = get_vista(case, "test_engineer")
    omissions = view["omessi"]
    omission_types = [omission["tipo"] for omission in omissions]
    assert list(dict.fromkeys(omission_types)) == [
        "scenari",
        "sintesi_fonte",
        "esecuzioni_test",
    ]
    assert omission_types.count("scenari") == 10
    assert omission_types.count("sintesi_fonte") == 4
    assert omission_types.count("esecuzioni_test") == 3
    assert all(len(summary["sintesi"]) == 200 for summary in view["fonti"])
    assert all(
        len(test_case["esecuzioni"]) == 1 for test_case in view["test"]
    )
    assert len(
        json.dumps(view, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    ) <= VIEW_MAX_CHARS
    assert len(case.requisiti[0].scenari) == 1
    assert len(case.fonti[0].sintesi) == 1500
    assert len(case.test[0].esecuzioni) == 3


def test_view_raises_if_ordered_reductions_cannot_fit_remaining_content() -> None:
    huge_title = "Titolo " + "X" * VIEW_MAX_CHARS
    case = Case.model_validate(_case_data(titolo=huge_title))

    with pytest.raises(CaseViewTooLargeError) as error:
        get_vista(case, "coordinatore")
    assert error.value.actual_chars > error.value.max_chars


def test_unknown_agent_view_is_rejected() -> None:
    with pytest.raises(ValueError, match="Vista non definita"):
        get_vista(_small_ten_requirement_case(), "agente_sconosciuto")
