"""Correlation id propagado entre requisição HTTP, chamadas a parceiros e tasks Celery."""

import secrets
import uuid
from contextvars import ContextVar

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def get_correlation_id() -> str:
    value = _correlation_id.get()
    if value is None:
        value = new_correlation_id()
        _correlation_id.set(value)
    return value


def set_correlation_id(value: str | None) -> str:
    value = (value or "").strip()[:64] or new_correlation_id()
    _correlation_id.set(value)
    return value


def new_correlation_id() -> str:
    return uuid.uuid4().hex


# Sessão do parceiro (id opaco; no servidor é registry.ENV_SESSION); o token real fica só no cache do backend.
_partner_session: ContextVar[str] = ContextVar("partner_session", default="")


def get_partner_session() -> str:
    return _partner_session.get()


def set_partner_session(value: str | None) -> None:
    _partner_session.set((value or "").strip()[:128])


def partner_session_for_login() -> str:
    """Reaproveita a sessão atual: um mesmo id guarda o token de cada parceiro em que o usuário entrou."""
    return get_partner_session() or secrets.token_urlsafe(32)
