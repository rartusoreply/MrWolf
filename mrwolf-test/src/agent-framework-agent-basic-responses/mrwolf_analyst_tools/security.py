from __future__ import annotations

import re

from .constants import VALID_CUSTOMERS

_SECRET_QUERY_RE = re.compile(
    r"(?i)\b(sig|sp|sv|signature|api[-_ ]?key|token|code|client[_-]?secret)\s*[:=]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|[^&\s,;]+)"
)
_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_QUERY_STRING_RE = re.compile(r"\?(?:[A-Za-z0-9._~%-]+=[^\s&,'\"]*&?)+")
_LONG_KEY_RE = re.compile(
    r"\b(?=[A-Za-z0-9_+/=-]{24,}\b)"
    r"(?=[A-Za-z0-9_+/=-]*[A-Za-z])"
    r"(?=[A-Za-z0-9_+/=-]*\d)[A-Za-z0-9_+/=-]{24,}\b"
)
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_GUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-"
    r"[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.I,
)
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{7,}(?!\d)")


def safe_url(url: str) -> str:
    """Remove a URL completely from user-facing diagnostics."""
    return "<URL rimosso>"


def sanitize_detail(value: object, *, max_length: int = 300) -> str:
    """Redact URLs, query strings, and credential-like values in diagnostics."""
    try:
        text = str(value or "").replace("\r", " ").replace("\n", " ")
    except Exception:
        text = "<dettaglio errore non disponibile>"
    text = _URL_RE.sub(lambda match: safe_url(match.group(0)), text)
    text = _QUERY_STRING_RE.sub("?<query rimossa>", text)
    text = _SECRET_QUERY_RE.sub(lambda m: f"{m.group(1)}=<valore rimosso>", text)
    text = _LONG_KEY_RE.sub("<valore simile a chiave rimosso>", text)
    return text[:max_length]


def validate_search_privacy(query: str) -> str:
    """Reject customer identifiers and obvious PII before Azure AI Search."""
    normalized = " ".join(query.split())
    upper = normalized.upper()
    customer_hits = [
        customer for customer in VALID_CUSTOMERS
        if re.search(rf"(?<![A-Z0-9]){re.escape(customer)}(?![A-Z0-9])", upper)
    ]
    if customer_hits:
        raise ValueError("La ricerca standard non può contenere nomi cliente.")
    has_identifier = (
        _EMAIL_RE.search(normalized)
        or _GUID_RE.search(normalized)
        or _LONG_NUMBER_RE.search(normalized)
    )
    if has_identifier:
        raise ValueError("La ricerca standard non può contenere dati personali o identificativi.")
    if _URL_RE.search(normalized) or normalized.lower().endswith(".md"):
        raise ValueError("La ricerca standard deve contenere solo termini funzionali generici.")
    return normalized
