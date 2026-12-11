from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from .errors import AnalystToolError, FailureKind, HttpToolError
from .security import sanitize_detail


@dataclass(frozen=True)
class JsonHttpResult:
    status_code: int
    data: Any | None
    empty: bool = False


class SafeAsyncHttpClient:
    """HTTP transport with no automatic retry and no secret-bearing diagnostics."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def post_json(
        self,
        *,
        operation: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        payload: dict[str, Any],
    ) -> JsonHttpResult:
        try:
            response = await self._client.post(url, headers=headers, params=params, json=payload)
        except httpx.TimeoutException as exc:
            raise AnalystToolError(operation, FailureKind.UNCERTAIN, "timeout") from exc
        except httpx.NetworkError as exc:
            raise AnalystToolError(operation, FailureKind.UNCERTAIN, "errore di rete") from exc
        except httpx.HTTPError as exc:
            raise AnalystToolError(
                operation, FailureKind.CONFIGURATION, "errore HTTP locale"
            ) from exc

        if response.status_code < 200 or response.status_code >= 300:
            detail = ""
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    detail = (
                        parsed.get("errore")
                        or parsed.get("error")
                        or parsed.get("message")
                        or ""
                    )
            except ValueError:
                detail = ""
            raise HttpToolError(operation, response.status_code, sanitize_detail(detail))

        if not response.content or not response.text.strip():
            return JsonHttpResult(response.status_code, None, empty=True)
        try:
            return JsonHttpResult(response.status_code, response.json())
        except ValueError as exc:
            raise AnalystToolError(
                operation, FailureKind.UNCERTAIN, "risposta non interpretabile"
            ) from exc
