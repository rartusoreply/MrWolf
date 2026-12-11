from __future__ import annotations

import asyncio

from .clients import AnalystOpenApiClient
from .errors import AnalystToolError, FailureKind
from .models import (
    FileExistsRequest,
    SaveFunctionalSpecRequest,
    SaveFunctionalSpecResult,
    VerifiedSaveOutcome,
)
from .security import sanitize_detail


class VerifiedFunctionalSpecSaver:
    """Deterministic implementation of AS IS v6.25 §0.9 and §5.2.

    This coordinator is intentionally not exposed as a fourth agent tool. It is
    available to deterministic callers and tests, while Analyst receives exactly
    the three supplied operation names.
    """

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
        last_detail: str | None = None
        first_write_error: AnalystToolError | None = None

        try:
            writes += 1
            first_write = await self.client.salva_specifica_funzionale(request)
            last_detail = self._write_detail(first_write)
        except AnalystToolError as exc:
            first_write_error = exc
            last_detail = exc.detail

        try:
            checks += 1
            first_check = await self.client.verifica_esistenza_file(verify_request)
            if first_check.exists:
                return VerifiedSaveOutcome(
                    success=True,
                    file_name=request.file_name,
                    path=first_check.path,
                    write_attempts=writes,
                    verification_attempts=checks,
                )
        except AnalystToolError as exc:
            last_detail = exc.detail

        # Validation/auth/configuration failures are not repaired by inventing values.
        # All business fields were already validated and sent, so stop safely.
        if first_write_error and first_write_error.kind in {
            FailureKind.VALIDATION,
            FailureKind.AUTHENTICATION,
            FailureKind.CONFIGURATION,
        }:
            return VerifiedSaveOutcome(
                success=False,
                file_name=request.file_name,
                write_attempts=writes,
                verification_attempts=checks,
                detail=sanitize_detail(last_detail or "problema di configurazione dello strumento"),
            )

        if self.retry_backoff_seconds:
            await asyncio.sleep(self.retry_backoff_seconds)

        # One and only one write retry, with the identical validated business payload.
        try:
            writes += 1
            second_write = await self.client.salva_specifica_funzionale(request)
            last_detail = self._write_detail(second_write)
        except AnalystToolError as exc:
            last_detail = exc.detail

        try:
            checks += 1
            second_check = await self.client.verifica_esistenza_file(verify_request)
            if second_check.exists:
                return VerifiedSaveOutcome(
                    success=True,
                    file_name=request.file_name,
                    path=second_check.path,
                    write_attempts=writes,
                    verification_attempts=checks,
                )
        except AnalystToolError as exc:
            last_detail = exc.detail

        return VerifiedSaveOutcome(
            success=False,
            file_name=request.file_name,
            write_attempts=writes,
            verification_attempts=checks,
            detail=sanitize_detail(last_detail or "file non presente dopo i tentativi previsti"),
        )

    @staticmethod
    def _write_detail(result: SaveFunctionalSpecResult) -> str | None:
        if result.empty_response or result.success is None:
            return "esito della scrittura incerto"
        if result.success:
            return None
        return sanitize_detail(result.error or "scrittura non riuscita")
