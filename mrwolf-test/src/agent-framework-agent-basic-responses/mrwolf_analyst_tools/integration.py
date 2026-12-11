from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import httpx

from .clients import AnalystOpenApiClient
from .config import AnalystToolSettings
from .toolbox import AnalystToolbox
from .verified_save import VerifiedFunctionalSpecSaver


class AnalystToolRuntime:
    """Owns clients/tools without changing the existing multi-agent workflow graph."""

    def __init__(
        self,
        settings: AnalystToolSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.client = AnalystOpenApiClient(settings, transport=transport)
        self.verified_saver = VerifiedFunctionalSpecSaver(
            self.client,
            retry_backoff_seconds=settings.retry_backoff_seconds,
        )
        self.toolbox = AnalystToolbox(self.client, self.verified_saver)

    @classmethod
    def from_env(cls) -> "AnalystToolRuntime":
        return cls(AnalystToolSettings())

    def analyst_tools(self, existing: Iterable[Any] = ()) -> list[Any]:
        """Return existing Analyst tools plus exactly the three authorized tools."""
        return [*existing, *self.toolbox.agent_framework_tools()]

    async def aclose(self) -> None:
        await self.client.aclose()
