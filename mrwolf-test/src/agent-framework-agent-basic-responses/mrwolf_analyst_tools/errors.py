from __future__ import annotations

from enum import StrEnum

from .security import sanitize_detail


class FailureKind(StrEnum):
    TRANSIENT = "transient"
    VALIDATION = "validation"
    AUTHENTICATION = "authentication"
    CONFIGURATION = "configuration"
    UNCERTAIN = "uncertain"


class AnalystToolError(RuntimeError):
    """Safe exception that never carries a URL, payload, or credential."""

    def __init__(self, operation: str, kind: FailureKind, detail: str):
        self.operation = operation
        self.kind = kind
        self.detail = sanitize_detail(detail)
        super().__init__(f"{operation}: {kind.value}: {self.detail}")

    @property
    def may_retry_write(self) -> bool:
        return self.kind in {FailureKind.TRANSIENT, FailureKind.UNCERTAIN}


class HttpToolError(AnalystToolError):
    def __init__(self, operation: str, status_code: int, detail: str):
        self.status_code = status_code
        if status_code in {400, 409, 422}:
            kind = FailureKind.VALIDATION
        elif status_code in {401, 403}:
            kind = FailureKind.AUTHENTICATION
        elif status_code == 429 or status_code >= 500:
            kind = FailureKind.TRANSIENT
        else:
            kind = FailureKind.CONFIGURATION
        super().__init__(operation, kind, f"HTTP {status_code}. {detail}")
