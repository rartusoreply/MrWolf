import asyncio
import sys
import types

import httpx

from mrwolf_analyst_tools.clients import AnalystOpenApiClient
from mrwolf_analyst_tools.toolbox import AnalystToolbox


def test_only_three_tools_are_registered_for_analyst(settings, monkeypatch) -> None:
    fake_module = types.ModuleType("agent_framework")

    def tool(*, name, description, approval_mode):
        def decorate(function):
            function.tool_name = name
            function.tool_description = description
            function.approval_mode = approval_mode
            return function

        return decorate

    fake_module.tool = tool
    monkeypatch.setitem(sys.modules, "agent_framework", fake_module)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = AnalystOpenApiClient(settings, transport=httpx.MockTransport(handler))
    registered = AnalystToolbox(client).agent_framework_tools()

    assert [item.tool_name for item in registered] == [
        "cerca_documentazione_standard",
        "salva_specifica_funzionale",
        "verificaEsistenzaFile",
    ]
    asyncio.run(client.aclose())
