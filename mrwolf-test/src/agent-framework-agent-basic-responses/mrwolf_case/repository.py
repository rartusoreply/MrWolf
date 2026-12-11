from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Protocol

from .models import Case, CaseEvent


class CaseRepositoryError(Exception):
    """Errore base per le operazioni del repository Caso."""


class CaseNotFoundError(CaseRepositoryError):
    def __init__(self, case_id: str) -> None:
        super().__init__(f"Caso non trovato: {case_id}.")
        self.case_id = case_id


class CaseAlreadyExistsError(CaseRepositoryError):
    def __init__(self, case_id: str) -> None:
        super().__init__(f"Il Caso esiste già: {case_id}.")
        self.case_id = case_id


class CaseRevisionConflictError(CaseRepositoryError):
    def __init__(self, case_id: str, expected: int, actual: int) -> None:
        super().__init__(
            f"Conflitto di revision per il Caso {case_id}: "
            f"attesa {expected}, corrente {actual}."
        )
        self.case_id = case_id
        self.expected_revision = expected
        self.actual_revision = actual


class InvalidCaseCommitError(CaseRepositoryError):
    """Il commit non è coerente con Caso ed eventi forniti."""


class CaseRepository(Protocol):
    async def get_case(self, case_id: str) -> Case: ...

    async def list_events(self, case_id: str) -> list[CaseEvent]: ...

    async def commit(
        self,
        case: Case,
        events: Sequence[CaseEvent],
        expected_revision: int | None,
    ) -> None: ...


class InMemoryCaseRepository:
    def __init__(self) -> None:
        self._cases: dict[str, Case] = {}
        self._events: dict[str, list[CaseEvent]] = {}
        self._lock = asyncio.Lock()

    async def get_case(self, case_id: str) -> Case:
        async with self._lock:
            case = self._cases.get(case_id)
            if case is None:
                raise CaseNotFoundError(case_id)
            return case.model_copy(deep=True)

    async def list_events(self, case_id: str) -> list[CaseEvent]:
        async with self._lock:
            if case_id not in self._cases:
                raise CaseNotFoundError(case_id)
            return [event.model_copy(deep=True) for event in self._events[case_id]]

    async def commit(
        self,
        case: Case,
        events: Sequence[CaseEvent],
        expected_revision: int | None,
    ) -> None:
        async with self._lock:
            current = self._cases.get(case.id)
            if expected_revision is None:
                if current is not None:
                    raise CaseAlreadyExistsError(case.id)
                if case.revision != 1:
                    raise InvalidCaseCommitError(
                        "Un nuovo Caso deve iniziare alla revision 1."
                    )
                if self._events.get(case.id):
                    raise InvalidCaseCommitError(
                        "Un nuovo Caso non può avere eventi preesistenti."
                    )
            else:
                if current is None:
                    raise CaseNotFoundError(case.id)
                if current.revision != expected_revision:
                    raise CaseRevisionConflictError(
                        case.id, expected_revision, current.revision
                    )
                if case.revision != expected_revision + 1:
                    raise InvalidCaseCommitError(
                        "La revision salvata deve incrementare di uno."
                    )

            if not events:
                raise InvalidCaseCommitError("Il commit deve includere almeno un evento.")

            event_copies = [event.model_copy(deep=True) for event in events]
            existing_ids = {event.id for event in self._events.get(case.id, [])}
            new_ids: set[str] = set()
            for event in event_copies:
                if event.case_id != case.id or event.revision != case.revision:
                    raise InvalidCaseCommitError(
                        "Caso ed eventi devono avere ID e revision coerenti."
                    )
                if event.id in existing_ids or event.id in new_ids:
                    raise InvalidCaseCommitError(
                        f"ID evento duplicato: {event.id}."
                    )
                new_ids.add(event.id)

            new_case = case.model_copy(deep=True)
            new_events = [
                event.model_copy(deep=True)
                for event in self._events.get(case.id, [])
            ]
            new_events.extend(event_copies)

            self._cases[case.id] = new_case
            self._events[case.id] = new_events
