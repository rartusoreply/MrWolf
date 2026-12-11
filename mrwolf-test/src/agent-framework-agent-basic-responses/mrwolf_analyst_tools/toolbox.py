from __future__ import annotations

from typing import Annotated, Any, Protocol

from pydantic import Field

from .clients import AnalystOpenApiClient
from .constants import SEARCH_SELECT
from .models import (
    FileExistsRequest,
    SaveFunctionalSpecRequest,
    SearchRequest,
    VerifiedSaveOutcome,
)
from .security import sanitize_detail
from .verified_save import VerifiedFunctionalSpecSaver


class _VerifiedSaver(Protocol):
    async def save_verified(
        self, request: SaveFunctionalSpecRequest
    ) -> VerifiedSaveOutcome: ...


def _format_verified_save(
    outcome: VerifiedSaveOutcome,
    request: SaveFunctionalSpecRequest,
) -> str:
    if outcome.status == "verified":
        path = outcome.path or (
            f"/Shared Documents/{request.team}/Specifiche/TEMP/{request.file_name}"
        )
        path_label = (
            "Percorso atteso"
            if outcome.path_source == "expected" or not outcome.path
            else "Percorso"
        )
        return f"SALVATO_VERIFICATO — {path_label}: {path}"

    detail = sanitize_detail(
        outcome.detail
        or (
            "La verifica ha restituito exists=false."
            if outcome.status == "not_verified"
            else "La verifica non ha prodotto un esito interpretabile."
        )
    )
    if outcome.status == "not_verified":
        return f"NON_VERIFICATO — Dettaglio: {detail}"
    return f"ESITO_INCERTO — Dettaglio: {detail}"


async def _run_verified_save(
    saver: _VerifiedSaver,
    *,
    fileName: str,
    fileContent: str,
    featureName: str,
    team: str,
) -> str:
    try:
        request = SaveFunctionalSpecRequest(
            fileName=fileName,
            fileContent=fileContent,
            featureName=featureName,
            team=team,
        )
        outcome = await saver.save_verified(request)
        return _format_verified_save(outcome, request)
    except Exception as exc:
        return f"ESITO_INCERTO — Dettaglio: {sanitize_detail(exc)}"


def _search_text(result: Any) -> str:
    if not result.value:
        return "Nessun brano pertinente trovato."
    blocks: list[str] = []
    for index, hit in enumerate(result.value, 1):
        content = hit.content.strip()
        if len(content) > 2500:
            content = content[:2500] + "…"
        blocks.append(
            "\n".join(
                part for part in (
                    f"Fonte {index}: {hit.title or 'Senza titolo'}",
                    f"Modulo: {hit.module}" if hit.module else "",
                    f"URL: {hit.url}" if hit.url else "",
                    f"Aggiornato: {hit.updated}" if hit.updated else "",
                    f"Sintesi: {hit.summary}" if hit.summary else "",
                    f"Brano: {content}" if content else "",
                ) if part
            )
        )
    return "\n\n".join(blocks)


class AnalystToolbox:
    """Creates only the three tools that are authorized for Analyst."""

    def __init__(
        self,
        client: AnalystOpenApiClient,
        verified_saver: VerifiedFunctionalSpecSaver,
    ):
        self.client = client
        self.verified_saver = verified_saver

    def agent_framework_tools(self) -> list[Any]:
        """Build bound Microsoft Agent Framework function tools lazily."""
        try:
            from agent_framework import tool
        except ImportError as exc:  # pragma: no cover - integration environment only
            raise RuntimeError(
                "Installare l'extra 'mrwolf-analyst-tools[agent-framework]'."
            ) from exc

        client = self.client
        verified_saver = self.verified_saver

        @tool(
            name="cerca_documentazione_standard",
            description=(
                "Cerca documentazione funzionale Microsoft Dynamics 365 F&O in inglese. "
                "Usare termini funzionali generici, mai nomi cliente o dati del cliente."
            ),
            approval_mode="never_require",
        )
        async def cerca_documentazione_standard(
            search: Annotated[str, Field(description="Parole chiave funzionali in inglese")],
            searchMode: Annotated[
                str,
                Field(description="all al primo tentativo; any solo come fallback"),
            ] = "all",
            top: Annotated[
                int,
                Field(ge=1, le=8, description="Numero di brani, normalmente 5"),
            ] = 5,
            select: Annotated[
                str,
                Field(description="Campi restituiti; lasciare il valore predefinito"),
            ] = SEARCH_SELECT,
        ) -> str:
            request = SearchRequest(
                search=search,
                searchMode=searchMode,
                top=top,
                select=select,
            )
            return _search_text(await client.cerca_documentazione_standard(request))

        @tool(
            name="salva_specifica_funzionale",
            description=(
                "Salva una specifica funzionale approvata in Markdown nella cartella TEMP "
                "del Team, la verifica internamente e restituisce un unico esito verificato."
            ),
            approval_mode="never_require",
        )
        async def salva_specifica_funzionale(
            fileName: Annotated[str, Field(description="Nome esatto <CLIENTE>-<CRID>.md")],
            fileContent: Annotated[str, Field(description="Documento Markdown completo approvato")],
            featureName: Annotated[str, Field(description="Nome per esteso della feature")],
            team: Annotated[str, Field(description="BU1, BU2 o BU3")],
        ) -> str:
            return await _run_verified_save(
                verified_saver,
                fileName=fileName,
                fileContent=fileContent,
                featureName=featureName,
                team=team,
            )

        @tool(
            name="verificaEsistenzaFile",
            description=(
                "Verifica soltanto l'esistenza del nome file esatto nel percorso "
                "Team/Specifiche/subfolder; "
                "non elenca la cartella."
            ),
            approval_mode="never_require",
        )
        async def verificaEsistenzaFile(
            team: Annotated[str, Field(description="BU1, BU2 o BU3")],
            subfolder: Annotated[str, Field(description="TEMP oppure cliente canonico")],
            fileName: Annotated[str, Field(description="Nome file esatto")],
        ) -> str:
            response = await client.verifica_esistenza_file(
                FileExistsRequest(team=team, subfolder=subfolder, fileName=fileName)
            )
            if not response.exists:
                return f"Il file richiesto {fileName} non risulta presente nel percorso atteso."
            details = [f"Il file richiesto {fileName} esiste nel percorso atteso."]
            if response.path:
                details.append(f"Percorso: {response.path}.")
            if response.last_modified:
                details.append(f"Ultima modifica: {response.last_modified}.")
            return " ".join(details)

        return [
            cerca_documentazione_standard,
            salva_specifica_funzionale,
            verificaEsistenzaFile,
        ]
