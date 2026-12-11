import json

import httpx
import pytest

from mrwolf_analyst_tools.clients import AnalystOpenApiClient
from mrwolf_analyst_tools.models import SaveFunctionalSpecRequest
from mrwolf_analyst_tools.verified_save import VerifiedFunctionalSpecSaver


def request() -> SaveFunctionalSpecRequest:
    return SaveFunctionalSpecRequest(
        fileName="IRPLAST-CR1.md",
        fileContent="# Specifica approvata",
        featureName="Feature completa",
        team="BU2",
    )


async def test_success_requires_real_verification(settings) -> None:
    paths: list[str] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path == "/save":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(200, json={"esiste": True, "path": "/BU2/Specifiche/TEMP/file.md"})

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    try:
        outcome = await VerifiedFunctionalSpecSaver(
            client, retry_backoff_seconds=0
        ).save_verified(request())
    finally:
        await client.aclose()

    assert outcome.success is True
    assert paths == ["/save", "/verify"]
    assert outcome.write_attempts == 1
    assert outcome.verification_attempts == 1


async def test_empty_write_response_is_verified_before_retry(settings) -> None:
    paths: list[str] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path == "/save":
            return httpx.Response(200, content=b"")
        return httpx.Response(200, json={"esiste": True, "path": "/present"})

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    try:
        outcome = await VerifiedFunctionalSpecSaver(
            client, retry_backoff_seconds=0
        ).save_verified(request())
    finally:
        await client.aclose()

    assert outcome.success is True
    assert paths == ["/save", "/verify"]
    assert outcome.write_attempts == 1


async def test_negative_check_allows_one_identical_write_retry(settings) -> None:
    calls: list[tuple[str, bytes]] = []
    verify_count = 0

    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal verify_count
        calls.append((req.url.path, req.content))
        if req.url.path == "/save":
            return httpx.Response(200, json={"success": True})
        verify_count += 1
        return httpx.Response(200, json={"esiste": verify_count == 2, "path": "/present"})

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    try:
        outcome = await VerifiedFunctionalSpecSaver(
            client, retry_backoff_seconds=0
        ).save_verified(request())
    finally:
        await client.aclose()

    assert outcome.success is True
    assert [path for path, _ in calls] == ["/save", "/verify", "/save", "/verify"]
    save_payloads = [json.loads(body) for path, body in calls if path == "/save"]
    assert save_payloads[0] == save_payloads[1]
    assert outcome.write_attempts == 2
    assert outcome.verification_attempts == 2


async def test_failure_after_single_retry(settings) -> None:
    paths: list[str] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path == "/save":
            return httpx.Response(500, json={"error": "temporary"})
        return httpx.Response(200, json={"esiste": False})

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    try:
        outcome = await VerifiedFunctionalSpecSaver(
            client, retry_backoff_seconds=0
        ).save_verified(request())
    finally:
        await client.aclose()

    assert outcome.success is False
    assert paths == ["/save", "/verify", "/save", "/verify"]
    assert outcome.write_attempts == 2
    assert outcome.verification_attempts == 2
