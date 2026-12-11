from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

CaseType = Literal["CR", "PROBLEMA", "MIGRAZIONE", "SICUREZZA"]
CounterPrefix = Literal["F", "R", "D", "DEC", "T"]
CounterValue = Annotated[int, Field(ge=0)]
CaseStatus = Literal[
    "APERTO",
    "REQUISITI",
    "SOLUZIONE",
    "SPECIFICA",
    "REVISIONE_CLIENTE",
    "APPROVATO",
    "IN_SVILUPPO",
    "IN_TEST",
    "IN_ANALISI",
    "CAUSA_IDENTIFICATA",
    "IN_RISOLUZIONE",
    "VERIFICATO",
    "IN_CORSO",
    "IN_VERIFICA",
    "CHIUSO",
]

VALID_CUSTOMERS = (
    "MEI",
    "IRPLAST",
    "COMEM",
    "AUTOBLOK",
    "ANEST",
    "SABELT",
    "GALLINA",
    "TOYOTA",
    "HIND",
    "EMAK",
    "FEDRIGONI",
    "NEXION",
    "PETROVALVES",
    "VITTORIA",
    "CAI",
    "AIRC",
    "MICROLINO",
    "SILA",
    "PLRS",
    "DIVERSITECH",
    "GUALINI",
    "IPG",
    "ROTOTECH",
    "ORSOLINI",
    "Q8",
    "RETAIL",
)

_CUSTOMER_BY_CASEFOLD = {customer.casefold(): customer for customer in VALID_CUSTOMERS}
_FORBIDDEN_CRID_CHARACTERS = frozenset('/\\:*?"<>|')
_ID_PATTERNS = {
    "fonte": re.compile(r"F-\d{3}"),
    "requisito": re.compile(r"R-\d{3}"),
    "domanda": re.compile(r"D-\d{3}"),
    "decisione": re.compile(r"DEC-\d{3}"),
    "test": re.compile(r"T-\d{3}"),
    "nodo": re.compile(r"REQ-\d{3}(?:\.\d+|\(\d+\))*"),
    "scenario": re.compile(r"R-\d{3}-SM"),
}
_CASE_STATUS_BY_TYPE = {
    "CR": {
        "APERTO",
        "REQUISITI",
        "SOLUZIONE",
        "SPECIFICA",
        "REVISIONE_CLIENTE",
        "APPROVATO",
        "IN_SVILUPPO",
        "IN_TEST",
        "CHIUSO",
    },
    "PROBLEMA": {
        "APERTO",
        "IN_ANALISI",
        "CAUSA_IDENTIFICATA",
        "IN_RISOLUZIONE",
        "VERIFICATO",
        "CHIUSO",
    },
    "MIGRAZIONE": {"APERTO", "IN_CORSO", "IN_VERIFICA", "CHIUSO"},
    "SICUREZZA": {"APERTO", "IN_CORSO", "IN_VERIFICA", "CHIUSO"},
}


def _canonical_customer(value: str) -> str:
    canonical = _CUSTOMER_BY_CASEFOLD.get(value.strip().casefold())
    if canonical is None:
        raise ValueError("cliente non ammesso.")
    return canonical


def _canonical_case_id(value: str) -> str:
    if any(character.isspace() for character in value):
        raise ValueError("L'ID Caso non può contenere spazi.")
    customer, separator, crid = value.partition("-")
    if not separator or not crid:
        raise ValueError("L'ID Caso deve rispettare il formato <CLIENTE>-<CRID>.")
    if len(crid) > 100 or any(character in _FORBIDDEN_CRID_CHARACTERS for character in crid):
        raise ValueError("CRID non valido secondo il formato previsto.")
    return f"{_canonical_customer(customer)}-{crid}"


def _validate_pattern(value: str, kind: str) -> str:
    if _ID_PATTERNS[kind].fullmatch(value) is None:
        raise ValueError(f"ID {kind} non valido.")
    return value


def _validate_reference_id(value: str) -> str:
    if any(pattern.fullmatch(value) for pattern in _ID_PATTERNS.values()):
        return value
    try:
        return _canonical_case_id(value)
    except ValueError as exc:
        raise ValueError("ID collegato non valido.") from exc


def _require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Il datetime deve includere un fuso orario.")
    return value


class CaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(CaseModel):
    id: str
    tipo: str
    riferimento: str
    sintesi: str
    data: date

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "fonte")


class Scenario(CaseModel):
    id: str
    tipo: Literal["HAPPY", "ERROR", "EDGE"]
    nome: str
    given: str
    when: str
    then: str

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "scenario")

    @field_validator("nome")
    @classmethod
    def validate_name_word_count(cls, value: str) -> str:
        if len(value.split()) > 6:
            raise ValueError("Il nome dello scenario non può superare sei parole.")
        return value


class Requirement(CaseModel):
    id: str
    titolo: str
    testo: str
    criteri_accettazione: list[str] = Field(default_factory=list)
    stato: Literal[
        "BOZZA",
        "CONFERMATO",
        "MODIFICATO_DAL_CLIENTE",
        "ANNULLATO",
        "FUORI_SCOPE",
    ]
    fonti: list[str] = Field(default_factory=list)
    revisione: int
    nodo: str
    padre: str | None = None
    livello: int = Field(ge=1, le=10)
    origine: Literal["INTERVIEW", "DERIVATO_OVVIO", "DERIVATO_CONFERMATO"]
    provenienza: Literal["UTENTE", "DOCUMENTO_SORGENTE", "MISTO"]
    scenari: list[Scenario] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "requisito")

    @field_validator("fonti")
    @classmethod
    def validate_source_ids(cls, values: list[str]) -> list[str]:
        return [_validate_pattern(value, "fonte") for value in values]

    @field_validator("nodo", "padre")
    @classmethod
    def validate_node_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_pattern(value, "nodo")

    @model_validator(mode="after")
    def confirmed_requires_acceptance_criteria(self) -> Requirement:
        if self.stato == "CONFERMATO" and not self.criteri_accettazione:
            raise ValueError("Un requisito CONFERMATO deve avere criteri di accettazione.")
        return self


class Question(CaseModel):
    id: str
    testo: str
    per: Literal["CONSULENTE", "CLIENTE"]
    requisiti_collegati: list[str] = Field(default_factory=list)
    bloccante: bool
    stato: Literal["APERTA", "RISPOSTA", "RINVIATA", "CHIUSA"]
    risposta: str | None = None
    data_risposta: datetime | None = None

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "domanda")

    @field_validator("requisiti_collegati")
    @classmethod
    def validate_requirement_ids(cls, values: list[str]) -> list[str]:
        return [_validate_pattern(value, "requisito") for value in values]

    @field_validator("data_risposta")
    @classmethod
    def validate_answer_date(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _require_timezone(value)


class Decision(CaseModel):
    id: str
    testo: str
    deciso_da: str
    motivazione: str
    evidenze: list[str] = Field(default_factory=list)
    impatta: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "decisione")

    @field_validator("impatta")
    @classmethod
    def validate_impacted_ids(cls, values: list[str]) -> list[str]:
        return [_validate_reference_id(value) for value in values]


class SolutionOption(CaseModel):
    tipo: Literal[
        "CONFIGURAZIONE",
        "PERSONALIZZAZIONE_ESISTENTE",
        "RIUSO_ALTRO_CLIENTE",
        "NUOVA_PERSONALIZZAZIONE",
    ]
    descrizione: str
    evidenze: list[str] = Field(default_factory=list)
    rischi: list[str] = Field(default_factory=list)


class Solution(CaseModel):
    requisito: str
    opzioni: list[SolutionOption] = Field(default_factory=list)
    scelta: str
    decisione: str
    setup_previsto: str | None = None
    riferimento_catalogo: str | None = None

    @field_validator("requisito")
    @classmethod
    def validate_requirement_id(cls, value: str) -> str:
        return _validate_pattern(value, "requisito")

    @field_validator("decisione")
    @classmethod
    def validate_decision_id(cls, value: str) -> str:
        return _validate_pattern(value, "decisione")


class DocumentVersion(CaseModel):
    numero: int
    data: date
    stato: Literal[
        "BOZZA",
        "INVIATA_CLIENTE",
        "IN_REVISIONE",
        "APPROVATA",
        "CONSEGNATA_SVILUPPO",
    ]
    link: str
    riepilogo_modifiche: str


class Document(CaseModel):
    tipo: Literal["SPECIFICA", "SVILUPPO_MD", "PIANO_TEST", "MAPPING_MIGRAZIONE"]
    versione_corrente: int
    stato: Literal[
        "BOZZA",
        "INVIATA_CLIENTE",
        "IN_REVISIONE",
        "APPROVATA",
        "CONSEGNATA_SVILUPPO",
    ]
    link: str | None = None
    versioni: list[DocumentVersion] = Field(default_factory=list)


class TestExecution(CaseModel):
    data: date
    ambiente: str
    esito: Literal["DA_ESEGUIRE", "SUPERATO", "FALLITO"]
    evidenze: list[str] = Field(default_factory=list)
    eseguito_da: str


class CaseTest(CaseModel):
    id: str
    requisito: str
    tipo: Literal["POSITIVO", "ERRORE", "LIMITE"]
    passi: list[str] = Field(default_factory=list)
    risultato_atteso: str
    dati: JsonValue
    esecuzioni: list[TestExecution] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_pattern(value, "test")

    @field_validator("requisito")
    @classmethod
    def validate_requirement_id(cls, value: str) -> str:
        return _validate_pattern(value, "requisito")


class ProblemHypothesis(CaseModel):
    ipotesi: str
    stato: Literal["DA_VERIFICARE", "CONFERMATA", "ESCLUSA"]


class ProblemExtension(CaseModel):
    sintomo: str
    passi_riproduzione: list[str] = Field(default_factory=list)
    ipotesi: list[ProblemHypothesis] = Field(default_factory=list)
    causa: str


class MigrationExtension(CaseModel):
    entita: str
    mapping: dict[str, JsonValue]
    esito_caricamento: str


class SecurityExtension(CaseModel):
    periodo: str
    ruoli_proposti: list[str] = Field(default_factory=list)
    impatto_licenze: str


class Case(CaseModel):
    id: str
    tipo: CaseType
    cliente: str
    team: Literal["BU1", "BU2", "BU3"]
    titolo: str
    responsabile: str
    stato: CaseStatus = "APERTO"
    prossimo_passo: str | None = None
    agente_attivo: str | None = None
    in_attesa_di: Literal["CONSULENTE", "CLIENTE", "SISTEMA", "NESSUNO"]
    casi_collegati: list[str] = Field(default_factory=list)
    creato_il: datetime
    aggiornato_il: datetime
    revision: int = Field(ge=1)
    fonti: list[Source] = Field(default_factory=list)
    requisiti: list[Requirement] = Field(default_factory=list)
    domande: list[Question] = Field(default_factory=list)
    decisioni: list[Decision] = Field(default_factory=list)
    soluzioni: list[Solution] = Field(default_factory=list)
    documenti: list[Document] = Field(default_factory=list)
    test: list[CaseTest] = Field(default_factory=list)
    contatori: dict[CounterPrefix, CounterValue] = Field(default_factory=dict)
    problema: ProblemExtension | None = None
    migrazione: MigrationExtension | None = None
    sicurezza: SecurityExtension | None = None

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _canonical_case_id(value)

    @field_validator("cliente")
    @classmethod
    def validate_customer(cls, value: str) -> str:
        return _canonical_customer(value)

    @field_validator("casi_collegati")
    @classmethod
    def validate_related_case_ids(cls, values: list[str]) -> list[str]:
        return [_canonical_case_id(value) for value in values]

    @field_validator("creato_il", "aggiornato_il")
    @classmethod
    def validate_timestamps(cls, value: datetime) -> datetime:
        return _require_timezone(value)

    @model_validator(mode="after")
    def validate_id_customer_and_status(self) -> Case:
        customer_in_id = self.id.partition("-")[0]
        if customer_in_id != self.cliente:
            raise ValueError("Il cliente nell'ID deve corrispondere al campo cliente.")
        if self.stato not in _CASE_STATUS_BY_TYPE[self.tipo]:
            raise ValueError("Lo stato non è ammesso per il tipo di Caso.")
        expected_extension = {
            "problema": "PROBLEMA",
            "migrazione": "MIGRAZIONE",
            "sicurezza": "SICUREZZA",
        }
        for field_name, expected_type in expected_extension.items():
            if getattr(self, field_name) is not None and self.tipo != expected_type:
                raise ValueError(f"L'estensione {field_name} non è pertinente al tipo di Caso.")
        return self


class CaseEvent(CaseModel):
    id: str
    case_id: str
    quando: datetime
    chi: str
    oggetto: str
    azione: str
    prima: JsonValue
    dopo: JsonValue
    motivo: str
    revision: int = Field(ge=1)

    @field_validator("case_id")
    @classmethod
    def validate_case_id(cls, value: str) -> str:
        return _canonical_case_id(value)

    @field_validator("quando")
    @classmethod
    def validate_timestamp(cls, value: datetime) -> datetime:
        return _require_timezone(value)


__all__ = [
    "Case",
    "CaseEvent",
    "CaseTest",
    "Decision",
    "Document",
    "DocumentVersion",
    "MigrationExtension",
    "ProblemExtension",
    "ProblemHypothesis",
    "Question",
    "Requirement",
    "Scenario",
    "SecurityExtension",
    "Solution",
    "SolutionOption",
    "Source",
    "TestExecution",
    "VALID_CUSTOMERS",
]
