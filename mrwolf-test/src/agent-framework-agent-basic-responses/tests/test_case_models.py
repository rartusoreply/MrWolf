from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from mrwolf_case import (
    Case,
    CaseEvent,
    CaseTest,
    Decision,
    Document,
    DocumentVersion,
    MigrationExtension,
    ProblemExtension,
    ProblemHypothesis,
    Question,
    Requirement,
    Scenario,
    SecurityExtension,
    Solution,
    SolutionOption,
    Source,
    TestExecution as Execution,
)


def _case_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "id": "IRPLAST-CR045",
        "tipo": "CR",
        "cliente": "IRPLAST",
        "team": "BU1",
        "titolo": "Gestione ordini",
        "responsabile": "Consulente",
        "in_attesa_di": "NESSUNO",
        "creato_il": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "aggiornato_il": datetime(2026, 1, 2, tzinfo=timezone.utc),
        "revision": 1,
    }
    data.update(overrides)
    return data


def _requirement_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "id": "R-001",
        "titolo": "Validare ordini",
        "testo": "Gli ordini devono essere validati.",
        "stato": "BOZZA",
        "revisione": 1,
        "nodo": "REQ-001",
        "livello": 1,
        "origine": "INTERVIEW",
        "provenienza": "UTENTE",
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    ("case_id", "expected"),
    [
        ("IRPLAST-CRTESTX", "IRPLAST-CRTESTX"),
        ("IRPLAST-CRSALVA01", "IRPLAST-CRSALVA01"),
        ("IRPLAST-cr32", "IRPLAST-cr32"),
        ("irplast-CR32", "IRPLAST-CR32"),
    ],
)
def test_case_id_accepts_crid_format_and_canonicalizes_customer(
    case_id: str, expected: str
) -> None:
    case = Case.model_validate(_case_data(id=case_id, cliente=" irplast "))

    assert case.id == expected
    assert case.cliente == "IRPLAST"


@pytest.mark.parametrize(
    "case_id",
    [
        "IRPLAST-CR TESTX",
        "IRPLAST-CR/TESTX",
        "IRPLAST-CR\\TESTX",
        "IRPLAST-CR:TESTX",
        "IRPLAST-CR*TESTX",
        "IRPLAST-CR?TESTX",
        'IRPLAST-CR"TESTX',
        "IRPLAST-CR<TESTX",
        "IRPLAST-CR>TESTX",
        "IRPLAST-CR|TESTX",
        "IRPLAST-",
        f"IRPLAST-{'C' * 101}",
        "CLIENTE-CRTESTX",
    ],
)
def test_case_id_rejects_invalid_crid_or_customer(case_id: str) -> None:
    with pytest.raises(ValidationError):
        Case.model_validate(_case_data(id=case_id))


def test_customer_is_required_and_normalized_case_insensitively() -> None:
    case = Case.model_validate(_case_data(id="MEI-CR045", cliente="  mei "))

    assert case.cliente == "MEI"

    with pytest.raises(ValidationError, match="cliente non ammesso"):
        Case.model_validate(_case_data(cliente="CLIENTE"))


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (Source, {"id": "F-01", "tipo": "email", "riferimento": "ref", "sintesi": "s", "data": date(2026, 1, 1)}),
        (Requirement, _requirement_data(id="R-01")),
        (
            Question,
            {
                "id": "D-1",
                "testo": "Domanda",
                "per": "CLIENTE",
                "bloccante": False,
                "stato": "APERTA",
            },
        ),
        (
            Decision,
            {"id": "DEC-1", "testo": "Decisione", "deciso_da": "utente", "motivazione": "motivo"},
        ),
        (
            CaseTest,
            {"id": "T-1", "requisito": "R-001", "tipo": "POSITIVO", "risultato_atteso": "OK", "dati": {}},
        ),
        (
            Scenario,
            {"id": "R-001-SM-2", "tipo": "HAPPY", "nome": "Scenario", "given": "g", "when": "w", "then": "t"},
        ),
    ],
)
def test_entity_ids_reject_malformed_formats(model: type, data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(data)


def test_requirement_node_and_source_references_are_validated() -> None:
    with pytest.raises(ValidationError):
        Requirement.model_validate(_requirement_data(nodo="REQ-01"))

    with pytest.raises(ValidationError):
        Requirement.model_validate(_requirement_data(fonti=["F-01"]))

    Requirement.model_validate(_requirement_data(nodo="REQ-001.2(3)", padre="REQ-001"))


def test_case_state_must_be_allowed_for_case_type() -> None:
    assert Case.model_validate(_case_data()).stato == "APERTO"
    assert Case.model_validate(_case_data(tipo="PROBLEMA", stato="IN_ANALISI")).stato == "IN_ANALISI"
    assert Case.model_validate(_case_data(tipo="MIGRAZIONE", stato="IN_CORSO")).stato == "IN_CORSO"
    assert Case.model_validate(_case_data(tipo="SICUREZZA", stato="IN_VERIFICA")).stato == "IN_VERIFICA"

    with pytest.raises(ValidationError, match="non è ammesso"):
        Case.model_validate(_case_data(tipo="PROBLEMA", stato="SPECIFICA"))

    with pytest.raises(ValidationError):
        Case.model_validate(_case_data(stato="STATO_NON_AMMESSO"))


def test_case_extensions_must_match_case_type_when_present() -> None:
    extension = {"sintomo": "Errore", "causa": "Da verificare"}

    Case.model_validate(_case_data(tipo="PROBLEMA", problema=extension))

    with pytest.raises(ValidationError, match="non è pertinente"):
        Case.model_validate(_case_data(tipo="CR", problema=extension))


@pytest.mark.parametrize("status_field", ["stato"])
def test_nested_models_reject_unlisted_statuses(status_field: str) -> None:
    data = _requirement_data()
    data[status_field] = "IGNOTO"
    with pytest.raises(ValidationError):
        Requirement.model_validate(data)

    with pytest.raises(ValidationError):
        Question.model_validate(
            {
                "id": "D-001",
                "testo": "Domanda",
                "per": "CLIENTE",
                "bloccante": False,
                "stato": "IGNOTO",
            }
        )

    with pytest.raises(ValidationError):
        Document.model_validate(
            {"tipo": "SPECIFICA", "versione_corrente": 1, "stato": "IGNOTO"}
        )


def test_draft_requirement_may_omit_acceptance_criteria_and_scenarios() -> None:
    requirement = Requirement.model_validate(_requirement_data())

    assert requirement.criteri_accettazione == []
    assert requirement.scenari == []


def test_confirmed_requirement_requires_acceptance_criteria() -> None:
    with pytest.raises(ValidationError, match="criteri di accettazione"):
        Requirement.model_validate(_requirement_data(stato="CONFERMATO"))

    requirement = Requirement.model_validate(
        _requirement_data(stato="CONFERMATO", criteri_accettazione=["Ordine valido"])
    )
    assert requirement.criteri_accettazione == ["Ordine valido"]


@pytest.mark.parametrize(("level", "valid"), [(1, True), (10, True), (0, False), (11, False)])
def test_requirement_level_is_limited_to_one_through_ten(level: int, valid: bool) -> None:
    if valid:
        assert Requirement.model_validate(_requirement_data(livello=level)).livello == level
    else:
        with pytest.raises(ValidationError):
            Requirement.model_validate(_requirement_data(livello=level))


def test_all_lists_default_to_empty_and_optional_fields_to_none() -> None:
    case = Case.model_validate(_case_data())
    requirement = Requirement.model_validate(_requirement_data())
    question = Question.model_validate(
        {
            "id": "D-001",
            "testo": "Domanda",
            "per": "CONSULENTE",
            "bloccante": False,
            "stato": "APERTA",
        }
    )

    assert case.casi_collegati == []
    assert case.fonti == []
    assert case.requisiti == []
    assert case.domande == []
    assert case.decisioni == []
    assert case.soluzioni == []
    assert case.documenti == []
    assert case.test == []
    assert case.prossimo_passo is None
    assert case.agente_attivo is None
    assert requirement.fonti == []
    assert requirement.padre is None
    assert question.requisiti_collegati == []
    assert question.risposta is None
    assert question.data_risposta is None


def test_case_counters_default_empty_and_reject_invalid_entries() -> None:
    case = Case.model_validate(_case_data())
    assert case.contatori == {}

    counted = Case.model_validate(_case_data(contatori={"F": 3, "DEC": 1}))
    restored = Case.model_validate_json(counted.model_dump_json())
    assert restored.contatori == {"F": 3, "DEC": 1}

    with pytest.raises(ValidationError):
        Case.model_validate(_case_data(contatori={"UNKNOWN": 1}))

    with pytest.raises(ValidationError):
        Case.model_validate(_case_data(contatori={"R": -1}))


def test_remaining_nested_lists_default_to_empty() -> None:
    decision = Decision(
        id="DEC-001", testo="Decisione", deciso_da="Cliente", motivazione="Motivo"
    )
    solution = Solution(
        requisito="R-001", scelta="Configurazione", decisione="DEC-001"
    )
    option = SolutionOption(tipo="CONFIGURAZIONE", descrizione="Standard")
    document = Document(tipo="SPECIFICA", versione_corrente=1, stato="BOZZA")
    case_test = CaseTest(
        id="T-001",
        requisito="R-001",
        tipo="POSITIVO",
        risultato_atteso="OK",
        dati={},
    )
    execution = Execution(data=date(2026, 1, 1), ambiente="UAT", esito="DA_ESEGUIRE", eseguito_da="QA")
    problem = ProblemExtension(sintomo="Errore", causa="Da verificare")
    migration = MigrationExtension(entita="Cliente", mapping={}, esito_caricamento="In attesa")
    security = SecurityExtension(periodo="2026", impatto_licenze="Da valutare")

    assert decision.evidenze == decision.impatta == []
    assert solution.opzioni == []
    assert option.evidenze == option.rischi == []
    assert document.versioni == []
    assert case_test.passi == case_test.esecuzioni == []
    assert execution.evidenze == []
    assert problem.passi_riproduzione == problem.ipotesi == []
    assert security.ruoli_proposti == []
    assert migration.mapping == {}


def test_datetime_fields_require_timezone() -> None:
    with pytest.raises(ValidationError, match="fuso orario"):
        Case.model_validate(
            _case_data(creato_il=datetime(2026, 1, 1), aggiornato_il=datetime(2026, 1, 2))
        )

    with pytest.raises(ValidationError, match="fuso orario"):
        CaseEvent.model_validate(
            {
                "id": "EV-1",
                "case_id": "IRPLAST-CR045",
                "quando": datetime(2026, 1, 1),
                "chi": "utente",
                "oggetto": "R-001",
                "azione": "creazione",
                "prima": None,
                "dopo": {"stato": "BOZZA"},
                "motivo": "inizio",
                "revision": 1,
            }
        )


def test_complete_case_json_round_trip_preserves_data() -> None:
    case = Case.model_validate(
        _case_data(
            tipo="PROBLEMA",
            stato="IN_ANALISI",
            prossimo_passo="Verificare l'errore",
            agente_attivo="Analyst",
            in_attesa_di="CONSULENTE",
            casi_collegati=["IRPLAST-CR044"],
            revision=3,
            fonti=[
                {
                    "id": "F-001",
                    "tipo": "DOCUMENTO",
                    "riferimento": "https://example.test/doc",
                    "sintesi": "Specifiche sorgente",
                    "data": "2026-01-03",
                }
            ],
            requisiti=[
                {
                    **_requirement_data(
                        stato="CONFERMATO",
                        criteri_accettazione=["Il sistema salva l'ordine."],
                        fonti=["F-001"],
                        scenari=[
                            {
                                "id": "R-001-SM",
                                "tipo": "HAPPY",
                                "nome": "Ordine valido",
                                "given": "Anagrafica valida",
                                "when": "Salva ordine",
                                "then": "Ordine registrato",
                            }
                        ],
                    )
                }
            ],
            domande=[
                {
                    "id": "D-001",
                    "testo": "Quale priorità?",
                    "per": "CLIENTE",
                    "requisiti_collegati": ["R-001"],
                    "bloccante": True,
                    "stato": "RISPOSTA",
                    "risposta": "Alta",
                    "data_risposta": datetime(2026, 1, 3, 10, tzinfo=timezone.utc),
                }
            ],
            decisioni=[
                {
                    "id": "DEC-001",
                    "testo": "Usare la configurazione standard",
                    "deciso_da": "Cliente",
                    "motivazione": "Copre il requisito",
                    "evidenze": ["F-001"],
                    "impatta": ["R-001", "IRPLAST-CR044"],
                }
            ],
            soluzioni=[
                {
                    "requisito": "R-001",
                    "opzioni": [
                        {
                            "tipo": "CONFIGURAZIONE",
                            "descrizione": "Configurare il parametro",
                            "evidenze": ["F-001"],
                            "rischi": [],
                        }
                    ],
                    "scelta": "Configurazione standard",
                    "decisione": "DEC-001",
                    "setup_previsto": "Attivare il parametro",
                    "riferimento_catalogo": "CAT-1",
                }
            ],
            documenti=[
                {
                    "tipo": "SPECIFICA",
                    "versione_corrente": 2,
                    "stato": "IN_REVISIONE",
                    "link": "https://example.test/spec",
                    "versioni": [
                        {
                            "numero": 1,
                            "data": "2026-01-02",
                            "stato": "INVIATA_CLIENTE",
                            "link": "https://example.test/spec-v1",
                            "riepilogo_modifiche": "Prima versione",
                        }
                    ],
                }
            ],
            test=[
                {
                    "id": "T-001",
                    "requisito": "R-001",
                    "tipo": "POSITIVO",
                    "passi": ["Inserire ordine", "Salvare"],
                    "risultato_atteso": "Ordine registrato",
                    "dati": {"ordine": {"numero": "SO-1", "quantita": 2}},
                    "esecuzioni": [
                        {
                            "data": "2026-01-04",
                            "ambiente": "UAT",
                            "esito": "SUPERATO",
                            "evidenze": ["screenshot-1"],
                            "eseguito_da": "Tester",
                        }
                    ],
                }
            ],
            problema={
                "sintomo": "Ordine non salvato",
                "passi_riproduzione": ["Aprire ordine", "Salvare"],
                "ipotesi": [{"ipotesi": "Errore configurazione", "stato": "DA_VERIFICARE"}],
                "causa": "Configurazione da confermare",
            },
        )
    )

    restored = Case.model_validate_json(case.model_dump_json())

    assert restored == case
    assert restored.requisiti[0].scenari[0].then == "Ordine registrato"
    assert restored.test[0].dati["ordine"]["numero"] == "SO-1"
    assert restored.problema == case.problema


def test_case_event_json_round_trip_preserves_changed_values() -> None:
    event = CaseEvent.model_validate(
        {
            "id": "EV-001",
            "case_id": "IRPLAST-CR045",
            "quando": "2026-01-05T10:00:00Z",
            "chi": "Consulente",
            "oggetto": "R-001",
            "azione": "aggiornamento",
            "prima": {"stato": "BOZZA"},
            "dopo": {"stato": "CONFERMATO", "criteri_accettazione": ["C1"]},
            "motivo": "Requisito approvato",
            "revision": 4,
        }
    )

    restored = CaseEvent.model_validate_json(event.model_dump_json())
    assert restored == event
    assert restored.revision == 4


def test_scenario_name_is_limited_to_six_words() -> None:
    with pytest.raises(ValidationError, match="sei parole"):
        Scenario.model_validate(
            {
                "id": "R-001-SM",
                "tipo": "HAPPY",
                "nome": "uno due tre quattro cinque sei sette",
                "given": "g",
                "when": "w",
                "then": "t",
            }
        )


def test_nested_type_specific_extensions_validate_status() -> None:
    ProblemExtension.model_validate(
        {
            "sintomo": "Errore",
            "ipotesi": [{"ipotesi": "Setup", "stato": "CONFERMATA"}],
            "causa": "Setup incompleto",
        }
    )

    with pytest.raises(ValidationError):
        ProblemHypothesis.model_validate({"ipotesi": "Setup", "stato": "IGNOTO"})

    with pytest.raises(ValidationError):
        SolutionOption.model_validate({"tipo": "CUSTOM", "descrizione": "opzione"})

    with pytest.raises(ValidationError):
        Execution.model_validate(
            {"data": "2026-01-01", "ambiente": "UAT", "esito": "IGNOTO", "eseguito_da": "QA"}
        )

    with pytest.raises(ValidationError):
        DocumentVersion.model_validate(
            {
                "numero": 1,
                "data": "2026-01-01",
                "stato": "IGNOTO",
                "link": "link",
                "riepilogo_modifiche": "modifiche",
            }
        )
