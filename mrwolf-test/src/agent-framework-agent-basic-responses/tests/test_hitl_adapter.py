from __future__ import annotations

import inspect
from types import SimpleNamespace

from agent_framework._workflows._agent import WorkflowAgent

from hitl_adapter import build_text_response, install_text_reply_adapter


class PendingRequest:
    pass


def _pending(request_id: str = "request-1") -> dict[str, SimpleNamespace]:
    return {request_id: SimpleNamespace(data=PendingRequest())}


def _user_message(text: str, contents: list[object] | None = None) -> SimpleNamespace:
    return SimpleNamespace(role="user", text=text, contents=contents or [])


def test_install_text_reply_adapter_targets_installed_framework_method() -> None:
    method_name = install_text_reply_adapter()

    assert method_name == "_extract_function_responses"
    raw_method = inspect.getattr_static(WorkflowAgent, method_name)
    method = raw_method.__func__ if isinstance(raw_method, staticmethod) else raw_method
    assert getattr(method, "_text_reply_adapter", False) is True


def test_plain_text_with_one_pending_request_is_converted() -> None:
    result = build_text_response(
        [_user_message("  Risposta utente  ")],
        _pending(),
        PendingRequest,
        lambda text: {"answer": text},
    )

    assert result == {"request-1": {"answer": "Risposta utente"}}


def test_no_pending_request_is_not_converted() -> None:
    result = build_text_response(
        [_user_message("Risposta utente")],
        {},
        PendingRequest,
        lambda text: text,
    )

    assert result is None


def test_two_pending_requests_are_not_converted() -> None:
    pending = {
        "request-1": SimpleNamespace(data=PendingRequest()),
        "request-2": SimpleNamespace(data=PendingRequest()),
    }

    result = build_text_response(
        [_user_message("Risposta utente")],
        pending,
        PendingRequest,
        lambda text: text,
    )

    assert result is None


def test_structured_function_result_is_not_converted() -> None:
    message = _user_message(
        "Risposta utente",
        contents=[SimpleNamespace(type="function_result")],
    )

    result = build_text_response(
        [message],
        _pending(),
        PendingRequest,
        lambda text: text,
    )

    assert result is None


def test_empty_text_is_not_converted() -> None:
    result = build_text_response(
        [_user_message(" \n\t ")],
        _pending(),
        PendingRequest,
        lambda text: text,
    )

    assert result is None
