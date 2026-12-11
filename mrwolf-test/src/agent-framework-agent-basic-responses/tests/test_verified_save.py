from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx
import pytest

from mrwolf_analyst_tools.clients import AnalystOpenApiClient
from mrwolf_analyst_tools.config import AnalystToolSettings
from mrwolf_analyst_tools.errors import AnalystToolError, FailureKind
from mrwolf_analyst_tools.models import (
    FileExistsRequest,
    FileExistsResult,
    SaveFunctionalSpecRequest,
    SaveFunctionalSpecResult,
    VerifiedSaveOutcome,
)
from mrwolf_analyst_tools.toolbox import _run_verified_save
from mrwolf_analyst_tools.verified_save import VerifiedFunctionalSpecSaver


class FakeClient:
    def __init__(
        self,
        writes: Sequence[SaveFunctionalSpecResult | BaseException],
        verifications: Sequence[FileExistsResult | BaseException],
    ):
        self.writes = list(writes)
        self.verifications = list(verifications)
        self.write_calls: list[SaveFunctionalSpecRequest] = []
        self.verification_calls: list[FileExistsRequest] = []

    async def salva_specifica_funzionale(
        self, request: SaveFunctionalSpecRequest
    ) -> SaveFunctionalSpecResult:
        self.write_calls.append(request)
        result = self.writes.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    async def verifica_esistenza_file(
        self, request: FileExistsRequest
    ) -> FileExistsResult:
        self.verification_calls.append(request)
        result = self.verifications.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


class RaisingSaver:
    def __init__(self, error: Exception):
        self.error = error

    async def save_verified(self, request: SaveFunctionalSpecRequest) -> VerifiedSaveOutcome:
        raise self.error


def _write_success(path: str | None = None) -> SaveFunctionalSpecResult:
    return SaveFunctionalSpecResult(success=True, path=path)


def _exists(value: bool, path: str | None = None) -> FileExistsResult:
    return FileExistsResult(exists=value, path=path)


def _save_tool(saver: VerifiedFunctionalSpecSaver | RaisingSaver) -> str:
    return asyncio.run(
        _run_verified_save(
            saver,
            fileName="MEI-CR123.md",
            fileContent="# Specifica approvata",
            featureName="Funzionalità test",
            team="BU1",
        )
    )


def test_write_and_verification_success_returns_verified_path_once() -> None:
    client = FakeClient([_write_success("/write/path")], [_exists(True, "/verify/path")])
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result == "SALVATO_VERIFICATO — Percorso: /verify/path"
    assert len(client.write_calls) == 1
    assert len(client.verification_calls) == 1


def test_write_response_path_is_used_when_verification_path_is_missing() -> None:
    client = FakeClient([_write_success("/write/path")], [_exists(True)])
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result == "SALVATO_VERIFICATO — Percorso: /write/path"


def test_negative_verification_retries_once_then_succeeds() -> None:
    client = FakeClient(
        [_write_success(), _write_success()],
        [_exists(False), _exists(True, "/verified/path")],
    )
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result == "SALVATO_VERIFICATO — Percorso: /verified/path"
    assert len(client.write_calls) == 2
    assert client.write_calls[0] is client.write_calls[1]
    assert len(client.verification_calls) == 2


def test_two_negative_verifications_return_not_verified() -> None:
    client = FakeClient(
        [_write_success(), _write_success()],
        [_exists(False), _exists(False)],
    )
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result.startswith("NON_VERIFICATO — Dettaglio:")
    assert "exists=false" in result
    assert len(client.write_calls) == 2
    assert len(client.verification_calls) == 2


def test_write_timeout_then_positive_verification_does_not_retry_write() -> None:
    client = FakeClient(
        [httpx.ReadTimeout("write timed out")],
        [_exists(True)],
    )
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result == (
        "SALVATO_VERIFICATO — Percorso atteso: "
        "/Shared Documents/BU1/Specifiche/TEMP/MEI-CR123.md"
    )
    assert len(client.write_calls) == 1
    assert len(client.verification_calls) == 1


def test_validation_error_and_negative_verification_do_not_retry_write() -> None:
    validation_error = AnalystToolError(
        "salva_specifica_funzionale",
        FailureKind.VALIDATION,
        "payload non valido",
    )
    client = FakeClient([validation_error], [_exists(False)])
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result.startswith("NON_VERIFICATO — Dettaglio:")
    assert "payload non valido" in result
    assert len(client.write_calls) == 1
    assert len(client.verification_calls) == 1


def test_two_verification_errors_return_uncertain() -> None:
    client = FakeClient(
        [_write_success(), _write_success()],
        [
            httpx.ConnectError("verify failed first"),
            httpx.ConnectError("verify failed second"),
        ],
    )
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result.startswith("ESITO_INCERTO — Dettaglio:")
    assert "verify failed second" in result
    assert len(client.write_calls) == 2
    assert len(client.verification_calls) == 2


def test_unexpected_write_error_then_positive_verification_returns_verified() -> None:
    client = FakeClient([RuntimeError("write response lost")], [_exists(True, "/verified")])
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    result = _save_tool(saver)

    assert result == "SALVATO_VERIFICATO — Percorso: /verified"
    assert len(client.write_calls) == 1
    assert len(client.verification_calls) == 1


def test_cancelled_error_during_write_propagates() -> None:
    client = FakeClient([asyncio.CancelledError()], [])
    saver = VerifiedFunctionalSpecSaver(client, retry_backoff_seconds=0)

    with pytest.raises(asyncio.CancelledError):
        _save_tool(saver)

    assert len(client.write_calls) == 1
    assert client.verification_calls == []


def test_verification_converts_italian_response_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MRWOLF_SEARCH_ENDPOINT", "https://search.example")
    monkeypatch.setenv("MRWOLF_SEARCH_API_KEY", "local-test-key")
    monkeypatch.setenv(
        "MRWOLF_SAVE_URL",
        "https://flows.example/save?api-version=1&sp=test&sv=1&sig=placeholder",
    )
    monkeypatch.setenv(
        "MRWOLF_VERIFY_URL",
        "https://flows.example/verify?api-version=1&sp=test&sv=1&sig=placeholder",
    )
    settings = AnalystToolSettings()

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "esiste": True,
                "percorso": "/Shared Documents/BU1/Specifiche/TEMP/MEI-CR123.md",
                "ultimaModifica": "2026-12-07T12:00:00Z",
            },
        )

    client = AnalystOpenApiClient(
        settings,
        transport=httpx.MockTransport(handle),
    )

    async def verify() -> FileExistsResult:
        try:
            return await client.verifica_esistenza_file(
                FileExistsRequest(
                    team="BU1",
                    subfolder="TEMP",
                    fileName="MEI-CR123.md",
                )
            )
        finally:
            await client.aclose()

    result = asyncio.run(verify())

    assert result.exists is True
    assert result.path == "/Shared Documents/BU1/Specifiche/TEMP/MEI-CR123.md"
    assert result.last_modified == "2026-12-07T12:00:00Z"


def test_uncertain_result_redacts_signed_url() -> None:
    message = (
        "Request failed at "
        "https://flows.example/run?api-version=1&sp=scope&sv=1&sig=signature-secret"
    )

    result = _save_tool(RaisingSaver(RuntimeError(message)))

    assert result.startswith("ESITO_INCERTO — Dettaglio:")
    assert "https://" not in result
    assert "signature-secret" not in result
    assert "sig=" not in result


def test_uncertain_result_redacts_api_key_value() -> None:
    secret = "sample-api-key-secret-value"

    result = _save_tool(RaisingSaver(RuntimeError(f"Request rejected api-key={secret}")))

    assert result.startswith("ESITO_INCERTO — Dettaglio:")
    assert secret not in result
    assert "api-key=<valore rimosso>" in result
