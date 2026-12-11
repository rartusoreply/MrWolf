import json

import httpx
import pytest

from mrwolf_analyst_tools.clients import AnalystOpenApiClient
from mrwolf_analyst_tools.models import FileExistsRequest, SaveFunctionalSpecRequest, SearchRequest


async def test_three_contracts_and_no_internal_retry(settings) -> None:
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/search"):
            assert request.headers["api-key"] == "search-secret"
            assert request.url.params["api-version"] == "2024-07-01"
            return httpx.Response(200, json={"value": []})
        if request.url.path == "/save":
            payload = json.loads(request.content)
            assert set(payload) == {"fileName", "fileContent", "featureName", "team"}
            return httpx.Response(200, json={"success": True, "fileName": payload["fileName"]})
        if request.url.path == "/verify":
            payload = json.loads(request.content)
            assert set(payload) == {"team", "subfolder", "fileName"}
            return httpx.Response(200, json={"esiste": True, "path": "/safe/path"})
        return httpx.Response(404)

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.cerca_documentazione_standard(SearchRequest(search="shipment status"))
        save = await client.salva_specifica_funzionale(
            SaveFunctionalSpecRequest(
                fileName="IRPLAST-CR1.md",
                fileContent="# Specifica",
                featureName="Shipment status",
                team="BU2",
            )
        )
        check = await client.verifica_esistenza_file(
            FileExistsRequest(team="BU2", subfolder="TEMP", fileName="IRPLAST-CR1.md")
        )
    finally:
        await client.aclose()

    assert save.success is True
    assert check.exists is True
    assert len(calls) == 3
