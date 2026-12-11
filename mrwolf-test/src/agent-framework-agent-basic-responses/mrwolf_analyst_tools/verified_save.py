from __future__ import annotations

import asyncio

from .clients import AnalystOpenApiClient
from .errors import AnalystToolError, FailureKind
from .models import (
    FileExistsRequest,
    FileExistsResult,
    SaveFunctionalSpecRequest,
    SaveFunctionalSpecResult,
    VerifiedSaveOutcome,
)
from .security import sanitize_detail


class VerifiedFunctionalSpecSaver:
    """Save a functional specification and verify its existence in TEMP."""

    def __init__(self, client: AnalystOpenApiClient, *, retry_backoff_seconds: float = 0.5):
        self.client = client
        self.retry_backoff_seconds = retry_backoff_seconds

    async def save_verified(self, request: SaveFunctionalSpecRequest) -> VerifiedSaveOutcome:
        verify_request = FileExistsRequest(
            team=request.team,
            subfolder="TEMP",
            fileName=request.file_name,
        )
        writes = 0
        checks = 0
        last_write_detail: str | None = None
        last_verification_detail: str | None = None
        last_write_path: str | None = None

        def verified_outcome(check: FileExistsResult) -> VerifiedSaveOutcome:
            if check.path:
                path = check.path
                path_source = "verification"
            elif last_write_path:
                path = last_write_path
                path_source = "write_response"
            else:
                path = (
                    f"/Shared Documents/{request.team}/Specifiche/"
                    f"TEMP/{request.file_name}"
                )
                path_source = "expected"
            return VerifiedSaveOutcome(
                status="verified",
                file_name=request.file_name,
                path=path,
                path_source=path_source,
                write_attempts=writes,
                verification_attempts=checks,
            )

        async def write() -> Exception | None:
            nonlocal writes, last_write_detail, last_write_path
            writes += 1
            try:
                result = await self.client.salva_specifica_funzionale(request)
            except Exception as exc:
                last_write_detail = self._exception_detail(exc)
                return exc
            last_write_path = result.path or last_write_path
            last_write_detail = self._write_detail(result)
            return None

        async def verify() -> tuple[FileExistsResult | None, Exception | None]:
            nonlocal checks, last_verification_detail
            checks += 1
            try:
                result = await self.client.verifica_esistenza_file(verify_request)
            except Exception as exc:
                last_verification_detail = self._exception_detail(exc)
                return None, exc
            return result, None

        def not_verified_outcome(attempt: int) -> VerifiedSaveOutcome:
            detail = f"La verifica ha restituito exists=false al tentativo {attempt}."
            if last_write_detail:
                detail = f"{detail} Esito scrittura: {last_write_detail}"
            elif last_verification_detail:
                detail = f"{detail} Errore di verifica precedente: {last_verification_detail}"
            return VerifiedSaveOutcome(
                status="not_verified",
                file_name=request.file_name,
                write_attempts=writes,
                verification_attempts=checks,
                detail=sanitize_detail(detail),
            )

        def uncertain_outcome(detail: str | None) -> VerifiedSaveOutcome:
            return VerifiedSaveOutcome(
                status="uncertain",
                file_name=request.file_name,
                write_attempts=writes,
                verification_attempts=checks,
                detail=sanitize_detail(
                    detail or "La verifica non ha prodotto un esito interpretabile."
                ),
            )

        first_write_error = await write()
        first_check, first_check_error = await verify()

        if first_check and first_check.exists:
            return verified_outcome(first_check)

        if isinstance(first_write_error, AnalystToolError) and first_write_error.kind in {
            FailureKind.VALIDATION,
            FailureKind.AUTHENTICATION,
            FailureKind.CONFIGURATION,
        }:
            if first_check_error:
                return uncertain_outcome(last_verification_detail)
            return not_verified_outcome(1)

        if self.retry_backoff_seconds:
            await asyncio.sleep(self.retry_backoff_seconds)

        await write()
        second_check, second_check_error = await verify()
        if second_check and second_check.exists:
            return verified_outcome(second_check)
        if second_check_error:
            return uncertain_outcome(last_verification_detail)
        return not_verified_outcome(2)

    @staticmethod
    def _exception_detail(exc: Exception) -> str:
        detail = exc.detail if isinstance(exc, AnalystToolError) else str(exc)
        return sanitize_detail(detail)

    @staticmethod
    def _write_detail(result: SaveFunctionalSpecResult) -> str | None:
        if result.empty_response or result.success is None:
            return "esito della scrittura incerto"
        if result.success:
            return None
        return sanitize_detail(result.error or "scrittura non riuscita")
