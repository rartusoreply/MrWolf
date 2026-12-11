from __future__ import annotations

from typing import Any
from unittest import result

import httpx

from .config import AnalystToolSettings
from .constants import SEARCH_API_VERSION
from .errors import AnalystToolError, FailureKind, HttpToolError
from .http import SafeAsyncHttpClient
from .models import (
    FileExistsRequest,
    FileExistsResult,
    SaveFunctionalSpecRequest,
    SaveFunctionalSpecResult,
    SearchRequest,
    SearchResult,
)
from .security import sanitize_detail


class AnalystOpenApiClient:
    """Typed adapters for the three supplied OpenAPI operations.

    Every method performs exactly one HTTP call. Retry sequencing is deliberately
    kept outside these raw operations so a write is never repeated before a check.
    """

    def __init__(
        self,
        settings: AnalystToolSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.http = SafeAsyncHttpClient(
            timeout_seconds=settings.http_timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self.http.aclose()

    async def cerca_documentazione_standard(self, request: SearchRequest) -> SearchResult:
        url = f"{self.settings.search_endpoint}/indexes/mslearn/docs/search"
        result = await self.http.post_json(
            operation="cerca_documentazione_standard",
            url=url,
            headers={
                "api-key": self.settings.search_api_key.get_secret_value(),
                "Content-Type": "application/json",
            },
            params={"api-version": SEARCH_API_VERSION},
            payload=request.model_dump(by_alias=True),
        )
        if result.empty or not isinstance(result.data, dict):
            raise AnalystToolError(
                "cerca_documentazione_standard",
                FailureKind.UNCERTAIN,
                "risposta vuota o non valida",
            )
        data = dict(result.data)
        
        data.pop("@odata.context", None)

        for item in data.get("value", []):
            item.pop("@search.score", None)

        return SearchResult.model_validate(data) 
        
    

    async def salva_specifica_funzionale(
        self, request: SaveFunctionalSpecRequest
    ) -> SaveFunctionalSpecResult:
        result = await self.http.post_json(
            operation="salva_specifica_funzionale",
            url=self.settings.save_url.get_secret_value(),
            headers={"Content-Type": "application/json"},
            payload=request.model_dump(by_alias=True),
        )
        if result.empty:
            return SaveFunctionalSpecResult(empty_response=True)
        if not isinstance(result.data, dict):
            return SaveFunctionalSpecResult(empty_response=True)

        data: dict[str, Any] = result.data
        success = data.get("success")
        if not isinstance(success, bool):
            success = None
        return SaveFunctionalSpecResult(
            success=success,
            fileName=data.get("fileName") if isinstance(data.get("fileName"), str) else None,
            path=data.get("path") if isinstance(data.get("path"), str) else None,
            errore=sanitize_detail(data.get("errore")) if data.get("errore") else None,
            empty_response=False,
        )

    async def verifica_esistenza_file(self, request: FileExistsRequest) -> FileExistsResult:
        try:
            result = await self.http.post_json(
                operation="verificaEsistenzaFile",
                url=self.settings.verify_url.get_secret_value(),
                headers={"Content-Type": "application/json"},
                payload=request.model_dump(by_alias=True),
            )
        except HttpToolError as exc:
            if exc.status_code == 404:
                return FileExistsResult(esiste=False)
            raise
        if result.empty or not isinstance(result.data, dict):
            raise AnalystToolError(
                "verificaEsistenzaFile",
                FailureKind.UNCERTAIN,
                "esito della verifica non interpretabile",
            )
        if not isinstance(result.data.get("esiste"), bool):
            raise AnalystToolError(
                "verificaEsistenzaFile",
                FailureKind.UNCERTAIN,
                "campo esiste assente o non valido",
            )
        data = dict(result.data)

        if "percorso" in data:
            data["path"] = data.pop("percorso")

        if "ultimaModifica" in data:
            data["lastModified"] = data.pop("ultimaModifica")

        return FileExistsResult.model_validate(data)
