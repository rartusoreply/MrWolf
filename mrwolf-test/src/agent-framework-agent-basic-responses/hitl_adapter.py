"""Adattatore: risposta testuale dell'utente -> risposta strutturata attesa dal workflow.

Problema: quando un workflow di handoff e' esposto come agente e attende input
dall'utente, WorkflowAgent accetta solo function_result / function_approval_response.
Un normale messaggio di testo (Inspector, Teams, Copilot) solleva
"Unexpected content type while awaiting request info responses".

Soluzione: se c'e' UNA sola richiesta in sospeso di tipo HandoffAgentUserRequest e
l'input e' solo testo, lo convertiamo con HandoffAgentUserRequest.create_response().
In ogni altro caso si usa il comportamento originale del framework.
"""
from __future__ import annotations

import inspect
from typing import Any


def _message_text(msg: Any) -> str:
    text = getattr(msg, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    parts = []
    for c in getattr(msg, "contents", []) or []:
        if isinstance(c, str):
            parts.append(c)
        elif getattr(c, "type", None) == "text":
            parts.append(getattr(c, "text", "") or "")
    return "".join(parts)


def build_text_response(messages, pending, request_cls, create_response):
    """Ritorna {request_id: risposta} oppure None se l'adattatore non si applica.

    Logica pura (senza dipendenze dal framework) per poterla provare in isolamento.
    """
    if not pending or len(pending) != 1 or not messages:
        return None
    (request_id, event), = pending.items()
    if not isinstance(getattr(event, "data", None), request_cls):
        return None
    # Se c'e' gia' una risposta strutturata, non intervenire.
    for m in messages:
        for c in getattr(m, "contents", []) or []:
            if getattr(c, "type", None) in ("function_result", "function_approval_response",
                                             "computer_tool_result"):
                return None
    user_msgs = [m for m in messages if getattr(getattr(m, "role", None), "value", getattr(m, "role", None)) == "user"]
    if not user_msgs:
        return None
    text = _message_text(user_msgs[-1]).strip()
    if not text:
        return None
    return {request_id: create_response(text)}


def install_text_reply_adapter() -> str:
    """Applica la patch a WorkflowAgent. Ritorna il nome del metodo modificato."""
    from agent_framework._workflows._agent import WorkflowAgent
    from agent_framework.orchestrations import HandoffAgentUserRequest

    marker = "Unexpected content type while awaiting request info responses"
    target = None
    for name, fn in inspect.getmembers(WorkflowAgent, inspect.isfunction):
        try:
            if marker in inspect.getsource(fn):
                target = name
                break
        except (OSError, TypeError):
            continue
    if target is None:
        raise RuntimeError("Metodo di WorkflowAgent non trovato: versione del framework diversa da quella attesa.")

    raw = inspect.getattr_static(WorkflowAgent, target)
    is_static = isinstance(raw, staticmethod)
    original = raw.__func__ if is_static else raw
    if getattr(original, "_text_reply_adapter", False):
        return target  # gia' installato

    def patched(*args, **kwargs):
        positional = [a for a in args if not isinstance(a, WorkflowAgent)]
        messages = kwargs.get("input_messages", positional[0] if positional else None)
        pending = kwargs.get("pending_requests", positional[1] if len(positional) > 1 else None)
        converted = build_text_response(messages, pending, HandoffAgentUserRequest,
                                        HandoffAgentUserRequest.create_response)
        if converted is not None:
            return converted
        return original(*args, **kwargs)

    patched._text_reply_adapter = True
    setattr(WorkflowAgent, target, staticmethod(patched) if is_static else patched)
    return target
