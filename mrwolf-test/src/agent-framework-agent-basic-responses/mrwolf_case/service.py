from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import TypeVar
from uuid import uuid4

from pydantic import BaseModel

from .models import (
    Case,
    CaseEvent,
    CaseTest,
    Decision,
    Document,
    DocumentVersion,
    Question,
    Requirement,
    Solution,
    Source,
    TestExecution,
)
from .repository import (
    CaseRepository,
    CaseRevisionConflictError,
)

_CASE_TRANSITIONS = {
    "CR": {
        ("APERTO", "REQUISITI"),
        ("REQUISITI", "SOLUZIONE"),
        ("SOLUZIONE", "SPECIFICA"),
        ("SPECIFICA", "REVISIONE_CLIENTE"),
        ("REVISIONE_CLIENTE", "APPROVATO"),
        ("APPROVATO", "IN_SVILUPPO"),
        ("IN_SVILUPPO", "IN_TEST"),
        ("IN_TEST", "CHIUSO"),
        ("REVISIONE_CLIENTE", "SPECIFICA"),
        ("APPROVATO", "REVISIONE_CLIENTE"),
    },
    "PROBLEMA": {
        ("APERTO", "IN_ANALISI"),
        ("IN_ANALISI", "CAUSA_IDENTIFICATA"),
        ("CAUSA_IDENTIFICATA", "IN_RISOLUZIONE"),
        ("IN_RISOLUZIONE", "VERIFICATO"),
        ("VERIFICATO", "CHIUSO"),
    },
    "MIGRAZIONE": {
        ("APERTO", "IN_CORSO"),
        ("IN_CORSO", "IN_VERIFICA"),
        ("IN_VERIFICA", "CHIUSO"),
    },
    "SICUREZZA": {
        ("APERTO", "IN_CORSO"),
        ("IN_CORSO", "IN_VERIFICA"),
        ("IN_VERIFICA", "CHIUSO"),
    },
}

_COUNTER_COLLECTIONS = {
    "F": "fonti",
    "R": "requisiti",
    "D": "domande",
    "DEC": "decisioni",
    "T": "test",
}
_COUNTER_PATTERN = re.compile(r"^(F|R|D|DEC|T)-(\d{3})$")
_MILESTONE_STATES = {
    "INVIATA_CLIENTE",
    "APPROVATA",
    "CONSEGNATA_SVILUPPO",
}
_NON_SPEC_DOCUMENT_TYPES = {
    "SVILUPPO_MD",
    "PIANO_TEST",
    "MAPPING_MIGRAZIONE",
}
_UNSET = object()

ModelT = TypeVar("ModelT", bound=BaseModel)
Clock = Callable[[], datetime]


class CaseServiceError(Exception):
    """Errore base per le operazioni di dominio del Caso."""


class InvalidStateTransitionError(CaseServiceError):
    pass


class BlockingQuestionCannotBeDeferredError(CaseServiceError):
    pass


class BlockingQuestionApprovalError(CaseServiceError):
    pass


class MissingChangeReasonError(CaseServiceError):
    pass


class InvalidMutationError(CaseServiceError):
    pass


class CaseIdSequenceExhaustedError(CaseServiceError):
    def __init__(self, case_id: str, prefix: str) -> None:
        super().__init__(
            f"Sequenza ID {prefix} esaurita per il Caso {case_id}: limite 999."
        )
        self.case_id = case_id
        self.prefix = prefix


class ReferencedEntityNotFoundError(CaseServiceError):
    def __init__(self, entity_id: str) -> None:
        super().__init__(f"Elemento collegato non trovato: {entity_id}.")
        self.entity_id = entity_id


class CaseService:
    def __init__(
        self,
        repository: CaseRepository,
        clock: Clock | None = None,
    ) -> None:
        self._repository = repository
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def apri_caso(
        self,
        case: Case,
        *,
        chi: str,
        motivo: str | None = None,
    ) -> Case:
        actor = self._validate_actor(chi)
        if case.stato != "APERTO":
            raise InvalidStateTransitionError(
                "Un Caso deve essere aperto nello stato APERTO."
            )
        now = self._now_utc()
        case_data = case.model_dump(mode="python")
        case_data.update(
            revision=1,
            contatori={},
            creato_il=now,
            aggiornato_il=now,
        )
        created = Case.model_validate(case_data)
        event = self._make_event(
            case_id=created.id,
            revision=1,
            chi=actor,
            oggetto=created.id,
            azione="apri_caso",
            prima=None,
            dopo=created.model_dump(mode="json"),
            motivo=self._creation_reason(motivo),
            quando=now,
        )
        await self._repository.commit(created, [event], expected_revision=None)
        return created.model_copy(deep=True)

    async def leggi_caso(self, case_id: str) -> Case:
        return await self._repository.get_case(case_id)

    async def aggiorna_testata(
        self,
        case_id: str,
        campi: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        motivo: str | None = None,
    ) -> Case:
        allowed = {
            "titolo",
            "responsabile",
            "stato",
            "prossimo_passo",
            "agente_attivo",
            "in_attesa_di",
            "casi_collegati",
        }
        unknown = set(campi) - allowed
        if unknown:
            raise InvalidMutationError(
                f"Campi testata non modificabili: {', '.join(sorted(unknown))}."
            )

        actor = self._validate_actor(chi)
        current, events = await self._load_for_update(case_id, expected_revision)
        requested = dict(campi)
        if not requested:
            return current

        target_status = requested.get("stato", current.stato)
        if target_status != current.stato:
            self._validate_case_transition(current, str(target_status))
            if target_status == "APPROVATO" and not any(
                document.tipo == "SPECIFICA" and document.stato == "APPROVATA"
                for document in current.documenti
            ):
                raise InvalidStateTransitionError(
                    "Il Caso non può diventare APPROVATO senza una SPECIFICA APPROVATA."
                )

        data = current.model_dump(mode="python")
        data.update(requested)
        candidate_without_meta = Case.model_validate(data)
        before_json = current.model_dump(mode="json")
        after_json = candidate_without_meta.model_dump(mode="json")
        before, after = self._diff(before_json, after_json)
        if not after:
            return current

        reason = self._required_reason(motivo)
        now = self._now_utc()
        counters = self._normalized_counters(current, events)
        candidate = self._updated_case(
            current, {**requested, "contatori": counters}, now=now
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=case_id,
            revision=candidate.revision,
            chi=actor,
            oggetto=case_id,
            azione="aggiorna_testata",
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], current.revision)
        return candidate.model_copy(deep=True)

    async def salva_fonte(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        id: str | None = None,
        motivo: str | None = None,
    ) -> Case:
        return await self._save_collection_item(
            case_id,
            "fonti",
            "F",
            Source,
            dati,
            expected_revision=expected_revision,
            chi=chi,
            item_id=id,
            motivo=motivo,
            azione="salva_fonte",
        )

    async def salva_requisito(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        id: str | None = None,
        motivo: str | None = None,
    ) -> Case:
        return await self._save_collection_item(
            case_id,
            "requisiti",
            "R",
            Requirement,
            dati,
            expected_revision=expected_revision,
            chi=chi,
            item_id=id,
            motivo=motivo,
            azione="salva_requisito",
        )

    async def salva_domanda(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        id: str | None = None,
        motivo: str | None = None,
    ) -> Case:
        return await self._save_collection_item(
            case_id,
            "domande",
            "D",
            Question,
            dati,
            expected_revision=expected_revision,
            chi=chi,
            item_id=id,
            motivo=motivo,
            azione="salva_domanda",
            validate_item=self._validate_question,
        )

    async def rispondi_domanda(
        self,
        case_id: str,
        domanda_id: str,
        risposta: str,
        *,
        expected_revision: int,
        chi: str,
        motivo: str,
    ) -> Case:
        actor = self._validate_actor(chi)
        reason = self._required_reason(motivo)
        current, events = await self._load_for_update(case_id, expected_revision)
        index = self._find_index(current.domande, domanda_id)
        question = current.domande[index]
        if question.stato == "CHIUSA":
            raise InvalidMutationError("Una domanda CHIUSA non può ricevere una risposta.")
        if question.risposta == risposta and question.stato == "RISPOSTA":
            return current

        now = self._now_utc()
        updated = Question.model_validate(
            {
                **question.model_dump(mode="python"),
                "risposta": risposta,
                "stato": "RISPOSTA",
                "data_risposta": now,
            }
        )
        before, after = self._diff(
            question.model_dump(mode="json"), updated.model_dump(mode="json")
        )
        return await self._replace_collection_item(
            current,
            events,
            "domande",
            index,
            updated,
            item_id=domanda_id,
            expected_revision=expected_revision,
            actor=actor,
            reason=reason,
            action="rispondi_domanda",
            before=before,
            after=after,
            now=now,
        )

    async def registra_decisione(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        motivo: str | None = None,
    ) -> Case:
        return await self._save_collection_item(
            case_id,
            "decisioni",
            "DEC",
            Decision,
            dati,
            expected_revision=expected_revision,
            chi=chi,
            item_id=None,
            motivo=motivo,
            azione="registra_decisione",
        )

    async def salva_soluzione(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        motivo: str | None = None,
    ) -> Case:
        actor = self._validate_actor(chi)
        current, events = await self._load_for_update(case_id, expected_revision)
        payload = dict(dati)
        requirement_id = payload.get("requisito")
        if not isinstance(requirement_id, str):
            raise InvalidMutationError("La soluzione deve indicare un requisito.")
        index = next(
            (
                i
                for i, solution in enumerate(current.soluzioni)
                if solution.requisito == requirement_id
            ),
            None,
        )
        old = current.soluzioni[index] if index is not None else None
        if old is not None:
            reason = self._required_reason(motivo)
            data = old.model_dump(mode="python")
            data.update(payload)
            updated = Solution.model_validate(data)
            before, after = self._diff(
                old.model_dump(mode="json"), updated.model_dump(mode="json")
            )
            if not after:
                return current
            action = "salva_soluzione"
        else:
            reason = self._creation_reason(motivo)
            updated = Solution.model_validate(payload)
            before = {}
            after = updated.model_dump(mode="json")
            action = "salva_soluzione"

        now = self._now_utc()
        counters = self._normalized_counters(current, events)
        solutions = list(current.soluzioni)
        if index is None:
            solutions.append(updated)
        else:
            solutions[index] = updated
        candidate = self._updated_case(
            current, {"soluzioni": solutions, "contatori": counters}, now=now
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=case_id,
            revision=candidate.revision,
            chi=actor,
            oggetto=requirement_id,
            azione=action,
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], current.revision)
        return candidate.model_copy(deep=True)

    async def salva_test(
        self,
        case_id: str,
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        id: str | None = None,
        motivo: str | None = None,
    ) -> Case:
        return await self._save_collection_item(
            case_id,
            "test",
            "T",
            CaseTest,
            dati,
            expected_revision=expected_revision,
            chi=chi,
            item_id=id,
            motivo=motivo,
            azione="salva_test",
        )

    async def registra_esecuzione_test(
        self,
        case_id: str,
        test_id: str,
        dati_esecuzione: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        motivo: str,
    ) -> Case:
        actor = self._validate_actor(chi)
        reason = self._required_reason(motivo)
        current, events = await self._load_for_update(case_id, expected_revision)
        index = self._find_index(current.test, test_id)
        test_case = current.test[index]
        execution = TestExecution.model_validate(dict(dati_esecuzione))
        updated = CaseTest.model_validate(
            {
                **test_case.model_dump(mode="python"),
                "esecuzioni": [*test_case.esecuzioni, execution],
            }
        )
        before = {"esecuzioni": [e.model_dump(mode="json") for e in test_case.esecuzioni]}
        after = {"esecuzioni": [e.model_dump(mode="json") for e in updated.esecuzioni]}
        now = self._now_utc()
        return await self._replace_collection_item(
            current,
            events,
            "test",
            index,
            updated,
            item_id=test_id,
            expected_revision=expected_revision,
            actor=actor,
            reason=reason,
            action="registra_esecuzione_test",
            before=before,
            after=after,
            now=now,
        )

    async def collega_documento(
        self,
        case_id: str,
        tipo: str,
        link: str,
        stato: str,
        *,
        expected_revision: int,
        chi: str,
        motivo: str | None = None,
    ) -> Case:
        actor = self._validate_actor(chi)
        current, events = await self._load_for_update(case_id, expected_revision)
        if not link.strip():
            raise InvalidMutationError("Il link del documento è obbligatorio.")
        index = next(
            (i for i, document in enumerate(current.documenti) if document.tipo == tipo),
            None,
        )
        old = current.documenti[index] if index is not None else None
        if old is None:
            self._validate_document_transition(
                tipo=tipo,
                current_state=None,
                target_state=stato,
                operation="collega_documento",
                case_status=current.stato,
            )
            updated = Document(
                tipo=tipo,
                versione_corrente=0,
                stato=stato,
                link=link,
                versioni=[],
            )
            before: dict[str, object] = {}
            after: dict[str, object] = updated.model_dump(mode="json")
            reason = self._creation_reason(motivo)
        else:
            if old.stato == "CONSEGNATA_SVILUPPO" and link != old.link:
                raise InvalidStateTransitionError(
                    "Un documento CONSEGNATO_SVILUPPO è terminale."
                )
            self._validate_document_transition(
                tipo=tipo,
                current_state=old.stato,
                target_state=stato,
                operation="collega_documento",
                case_status=current.stato,
            )
            updated = Document.model_validate(
                {
                    **old.model_dump(mode="python"),
                    "stato": stato,
                    "link": link,
                }
            )
            before, after = self._diff(
                old.model_dump(mode="json"), updated.model_dump(mode="json")
            )
            if not after:
                return current
            reason = self._required_reason(motivo)

        now = self._now_utc()
        counters = self._normalized_counters(current, events)
        documents = list(current.documenti)
        if index is None:
            documents.append(updated)
        else:
            documents[index] = updated
        candidate = self._updated_case(
            current, {"documenti": documents, "contatori": counters}, now=now
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=case_id,
            revision=candidate.revision,
            chi=actor,
            oggetto=tipo,
            azione="collega_documento",
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], current.revision)
        return candidate.model_copy(deep=True)

    async def crea_snapshot_documento(
        self,
        case_id: str,
        tipo: str,
        stato: str,
        riepilogo_modifiche: str,
        *,
        expected_revision: int,
        chi: str,
        motivo: str,
    ) -> Case:
        actor = self._validate_actor(chi)
        reason = self._required_reason(motivo)
        if not riepilogo_modifiche.strip():
            raise InvalidMutationError("Il riepilogo modifiche è obbligatorio.")
        current, events = await self._load_for_update(case_id, expected_revision)
        index = next(
            (i for i, document in enumerate(current.documenti) if document.tipo == tipo),
            None,
        )
        if index is None:
            raise ReferencedEntityNotFoundError(f"Documento {tipo}")
        old = current.documenti[index]
        self._validate_document_transition(
            tipo=tipo,
            current_state=old.stato,
            target_state=stato,
            operation="crea_snapshot_documento",
            case_status=current.stato,
        )
        if tipo == "SPECIFICA" and stato == "APPROVATA":
            blocking = [
                question
                for question in current.domande
                if question.bloccante
                and question.stato not in {"RISPOSTA", "CHIUSA"}
            ]
            if blocking:
                raise BlockingQuestionApprovalError(
                    "La SPECIFICA non può essere approvata: "
                    "restano domande bloccanti aperte."
                )
        if not old.link or not old.link.strip():
            raise InvalidMutationError(
                "Impossibile creare lo snapshot: il documento non ha un link."
            )

        now = self._now_utc()
        version_number = old.versione_corrente + 1
        version = DocumentVersion(
            numero=version_number,
            data=now.date(),
            stato=stato,
            link=old.link,
            riepilogo_modifiche=riepilogo_modifiche,
        )
        updated = Document.model_validate(
            {
                **old.model_dump(mode="python"),
                "stato": stato,
                "versione_corrente": version_number,
                "versioni": [*old.versioni, version],
            }
        )
        before, after = self._diff(
            old.model_dump(mode="json"), updated.model_dump(mode="json")
        )
        counters = self._normalized_counters(current, events)
        documents = list(current.documenti)
        documents[index] = updated
        candidate = self._updated_case(
            current, {"documenti": documents, "contatori": counters}, now=now
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=case_id,
            revision=candidate.revision,
            chi=actor,
            oggetto=tipo,
            azione="crea_snapshot_documento",
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], current.revision)
        return candidate.model_copy(deep=True)

    async def storico(self, case_id: str) -> list[CaseEvent]:
        current = await self._repository.get_case(case_id)
        events = await self._repository.list_events(case_id)
        valid = [event for event in events if event.revision <= current.revision]
        return sorted(valid, key=lambda event: (event.revision, event.quando))

    async def _save_collection_item(
        self,
        case_id: str,
        collection_name: str,
        prefix: str,
        model_type: type[ModelT],
        dati: Mapping[str, object],
        *,
        expected_revision: int,
        chi: str,
        item_id: str | None,
        motivo: str | None,
        azione: str,
        validate_item: Callable[[ModelT], None] | None = None,
    ) -> Case:
        actor = self._validate_actor(chi)
        current, events = await self._load_for_update(case_id, expected_revision)
        payload = dict(dati)
        if "id" in payload:
            raise InvalidMutationError(
                "L'ID è assegnato dal servizio e non può essere fornito nel payload."
            )
        items = list(getattr(current, collection_name))
        index = None
        old: ModelT | None = None
        if item_id is not None:
            index = self._find_index(items, item_id)
            old = items[index]
            record_id = item_id
            data = old.model_dump(mode="python")
            data.update(payload)
            data["id"] = record_id
            updated = model_type.model_validate(data)
            if validate_item is not None:
                validate_item(updated)
            before, after = self._diff(
                old.model_dump(mode="json"), updated.model_dump(mode="json")
            )
            if not after:
                return current
            reason = self._required_reason(motivo)
        else:
            counters = self._normalized_counters(current, events)
            record_id, counters = self._allocate_id(current, prefix, counters)
            updated = model_type.model_validate({**payload, "id": record_id})
            if validate_item is not None:
                validate_item(updated)
            before = {}
            after = updated.model_dump(mode="json")
            reason = self._creation_reason(motivo)

        if index is None:
            items.append(updated)
        else:
            items[index] = updated
        now = self._now_utc()
        counters = self._normalized_counters(current, events)
        if item_id is None:
            counters[prefix] = int(record_id.rsplit("-", 1)[1])
        candidate = self._updated_case(
            current,
            {collection_name: items, "contatori": counters},
            now=now,
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=case_id,
            revision=candidate.revision,
            chi=actor,
            oggetto=record_id,
            azione=azione,
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], current.revision)
        return candidate.model_copy(deep=True)

    async def _replace_collection_item(
        self,
        current: Case,
        events: Sequence[CaseEvent],
        collection_name: str,
        index: int,
        updated_item: ModelT,
        *,
        item_id: str,
        expected_revision: int,
        actor: str,
        reason: str,
        action: str,
        before: dict[str, object],
        after: dict[str, object],
        now: datetime,
    ) -> Case:
        items = list(getattr(current, collection_name))
        items[index] = updated_item
        counters = self._normalized_counters(current, events)
        candidate = self._updated_case(
            current,
            {collection_name: items, "contatori": counters},
            now=now,
        )
        before, after = self._add_counter_delta(
            before, after, current.contatori, candidate.contatori
        )
        event = self._make_event(
            case_id=current.id,
            revision=candidate.revision,
            chi=actor,
            oggetto=item_id,
            azione=action,
            prima=before,
            dopo=after,
            motivo=reason,
            quando=now,
        )
        await self._repository.commit(candidate, [event], expected_revision)
        return candidate.model_copy(deep=True)

    async def _load_for_update(
        self, case_id: str, expected_revision: int
    ) -> tuple[Case, list[CaseEvent]]:
        current = await self._repository.get_case(case_id)
        if current.revision != expected_revision:
            raise CaseRevisionConflictError(
                case_id, expected_revision, current.revision
            )
        events = await self._repository.list_events(case_id)
        return current, events

    def _normalized_counters(
        self, case: Case, events: Sequence[CaseEvent]
    ) -> dict[str, int]:
        counters = dict(case.contatori)
        maximums = {prefix: 0 for prefix in _COUNTER_COLLECTIONS}
        for prefix, collection_name in _COUNTER_COLLECTIONS.items():
            for item in getattr(case, collection_name):
                maximums[prefix] = max(
                    maximums[prefix], self._number_in_id(item.id, prefix)
                )
        for event in events:
            if event.revision > case.revision:
                continue
            match = _COUNTER_PATTERN.fullmatch(event.oggetto)
            if match:
                prefix, number = match.groups()
                maximums[prefix] = max(maximums[prefix], int(number))
        normalized = {
            prefix: max(counters.get(prefix, 0), maximums[prefix])
            for prefix in _COUNTER_COLLECTIONS
        }
        return {
            prefix: value
            for prefix, value in normalized.items()
            if value > 0 or prefix in counters
        }

    def _allocate_id(
        self,
        case: Case,
        prefix: str,
        counters: dict[str, int],
    ) -> tuple[str, dict[str, int]]:
        next_number = counters.get(prefix, 0) + 1
        if next_number > 999:
            raise CaseIdSequenceExhaustedError(case.id, prefix)
        allocated = dict(counters)
        allocated[prefix] = next_number
        return f"{prefix}-{next_number:03d}", allocated

    @staticmethod
    def _number_in_id(value: str, prefix: str) -> int:
        match = _COUNTER_PATTERN.fullmatch(value)
        if match is None or match.group(1) != prefix:
            return 0
        return int(match.group(2))

    @staticmethod
    def _updated_case(
        current: Case,
        changes: Mapping[str, object],
        *,
        now: datetime,
    ) -> Case:
        data = current.model_dump(mode="python")
        data.update(changes)
        data["revision"] = current.revision + 1
        data["aggiornato_il"] = now
        return Case.model_validate(data)

    @staticmethod
    def _validate_case_transition(current: Case, target: str) -> None:
        if (current.stato, target) not in _CASE_TRANSITIONS[current.tipo]:
            raise InvalidStateTransitionError(
                f"Transizione Caso non ammessa: {current.stato} -> {target}."
            )

    @staticmethod
    def _validate_document_transition(
        *,
        tipo: str,
        current_state: str | None,
        target_state: str,
        operation: str,
        case_status: str,
    ) -> None:
        if current_state is None:
            if operation == "collega_documento" and target_state == "BOZZA":
                return
            raise InvalidStateTransitionError(
                f"Transizione documento non ammessa: nuovo -> {target_state}."
            )

        if operation == "collega_documento" and target_state == current_state:
            return

        if tipo == "SPECIFICA":
            allowed = {
                ("BOZZA", "INVIATA_CLIENTE", "crea_snapshot_documento"),
                ("INVIATA_CLIENTE", "IN_REVISIONE", "collega_documento"),
                ("IN_REVISIONE", "INVIATA_CLIENTE", "crea_snapshot_documento"),
                ("INVIATA_CLIENTE", "APPROVATA", "crea_snapshot_documento"),
                ("APPROVATA", "IN_REVISIONE", "collega_documento"),
                ("APPROVATA", "CONSEGNATA_SVILUPPO", "crea_snapshot_documento"),
            }
        elif tipo in _NON_SPEC_DOCUMENT_TYPES:
            allowed = {
                ("BOZZA", "IN_REVISIONE", "collega_documento"),
                ("IN_REVISIONE", "BOZZA", "collega_documento"),
                ("BOZZA", "APPROVATA", "crea_snapshot_documento"),
                ("IN_REVISIONE", "APPROVATA", "crea_snapshot_documento"),
                ("BOZZA", "CONSEGNATA_SVILUPPO", "crea_snapshot_documento"),
                ("IN_REVISIONE", "CONSEGNATA_SVILUPPO", "crea_snapshot_documento"),
                ("APPROVATA", "CONSEGNATA_SVILUPPO", "crea_snapshot_documento"),
            }
        else:
            raise InvalidMutationError(f"Tipo documento non valido: {tipo}.")

        transition = (current_state, target_state, operation)
        if transition not in allowed:
            raise InvalidStateTransitionError(
                f"Transizione documento non ammessa per {tipo}: "
                f"{current_state} -> {target_state} tramite {operation}."
            )
        if (
            tipo == "SPECIFICA"
            and current_state == "APPROVATA"
            and target_state == "IN_REVISIONE"
            and case_status != "REVISIONE_CLIENTE"
        ):
            raise InvalidStateTransitionError(
                "La SPECIFICA APPROVATA può tornare IN_REVISIONE solo "
                "con il Caso in REVISIONE_CLIENTE."
            )
        if target_state not in _MILESTONE_STATES and operation == "crea_snapshot_documento":
            raise InvalidStateTransitionError(
                f"Snapshot non ammesso verso lo stato {target_state}."
            )

    @staticmethod
    def _validate_question(question: Question) -> None:
        if question.bloccante and question.stato == "RINVIATA":
            raise BlockingQuestionCannotBeDeferredError(
                "Una domanda bloccante non può essere rinviata."
            )

    @staticmethod
    def _find_index(items: Sequence[BaseModel], item_id: str) -> int:
        for index, item in enumerate(items):
            if getattr(item, "id", None) == item_id:
                return index
        raise ReferencedEntityNotFoundError(item_id)

    @staticmethod
    def _diff(
        before: Mapping[str, object], after: Mapping[str, object]
    ) -> tuple[dict[str, object], dict[str, object]]:
        changed = {
            key
            for key in set(before) | set(after)
            if before.get(key, _UNSET) != after.get(key, _UNSET)
        }
        return (
            {key: before[key] for key in changed if key in before},
            {key: after[key] for key in changed if key in after},
        )

    @staticmethod
    def _add_counter_delta(
        before: dict[str, object],
        after: dict[str, object],
        old: Mapping[str, int],
        new: Mapping[str, int],
    ) -> tuple[dict[str, object], dict[str, object]]:
        changed = {
            key
            for key in set(old) | set(new)
            if old.get(key, _UNSET) != new.get(key, _UNSET)
        }
        if changed:
            before = dict(before)
            after = dict(after)
            before["contatori"] = {key: old.get(key) for key in changed}
            after["contatori"] = {key: new.get(key) for key in changed}
        return before, after

    def _make_event(
        self,
        *,
        case_id: str,
        revision: int,
        chi: str,
        oggetto: str,
        azione: str,
        prima: object,
        dopo: object,
        motivo: str,
        quando: datetime,
    ) -> CaseEvent:
        return CaseEvent(
            id=str(uuid4()),
            case_id=case_id,
            quando=quando,
            chi=chi,
            oggetto=oggetto,
            azione=azione,
            prima=prima,
            dopo=dopo,
            motivo=motivo,
            revision=revision,
        )

    def _now_utc(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Il clock del servizio deve restituire un datetime timezone-aware.")
        return value.astimezone(timezone.utc)

    @staticmethod
    def _validate_actor(chi: str) -> str:
        if not chi.strip():
            raise InvalidMutationError("Il campo chi è obbligatorio.")
        return chi.strip()

    @staticmethod
    def _creation_reason(motivo: str | None) -> str:
        if motivo is None or not motivo.strip():
            return "Creazione"
        return motivo.strip()

    @staticmethod
    def _required_reason(motivo: str | None) -> str:
        if motivo is None or not motivo.strip():
            raise MissingChangeReasonError(
                "Il motivo è obbligatorio per questa modifica."
            )
        return motivo.strip()
