from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from .constants import VALID_CUSTOMERS

_SECRET_QUERY_RE = re.compile(
    r"(?i)(sig|signature|api[-_]?key|token|code|client_secret)=([^&\s]+)"
)
_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_GUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-"
    r"[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.I,
)
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{7,}(?!\d)")


def safe_url(url: str) -> str:
    """Return only scheme/host/path; never expose signed query strings."""
    try:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return "<url-redacted>"


def sanitize_detail(value: object, *, max_length: int = 300) -> str:
    """Redact common credentials and URLs from externally supplied error text."""
    text = str(value or "").replace("\r", " ").replace("\n", " ")
    text = _SECRET_QUERY_RE.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    text = _URL_RE.sub(lambda m: safe_url(m.group(0)), text)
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
