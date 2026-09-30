"""OAuth2 (password grant) da V8. Token no cache com chave própria do parceiro.

Não há credencial fixa: login() troca e-mail/senha/client_id/audience digitados (na página ou no terminal, nos
comandos de gestão) pelo token, guarda o token na sessão do usuário e devolve o id opaco. A senha nunca é gravada.
"""

import time

import httpx
from django.core.cache import cache

from core import integration_log
from core.correlation import get_partner_session, partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError

from .mappers import error_message_of

SESSION_EXPIRED = "Sessão da V8 expirada. Entre novamente com seu login."
_SAFETY_MARGIN = 300  # renova 5 min antes de expirar


def session_key(session: str) -> str:
    return f"partner:v8:session:{session}"


def logout() -> None:
    if session := get_partner_session():
        cache.delete(session_key(session))


def _ttl(data: dict) -> int:
    return max(int(data.get("expires_in", 86400)) - _SAFETY_MARGIN, 60)


class V8Auth:
    def __init__(self, config):
        self.config = config

    def login(self, username: str, password: str, client_id: str, audience: str) -> str:
        try:
            data = self._fetch(username, password, client_id, audience)
        except PartnerError as exc:
            if exc.code == ErrorCode.PARTNER_AUTH_ERROR:
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="E-mail ou senha da V8 inválidos.") from exc
            raise
        session = partner_session_for_login()
        cache.set(session_key(session), data["access_token"], _ttl(data))
        return session

    def token(self) -> str:
        session = get_partner_session()
        if token := session and cache.get(session_key(session)):
            return token
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sessão sem token", message=SESSION_EXPIRED)

    def _fetch(self, username: str, password: str, client_id: str, audience: str) -> dict:
        form = {
            "grant_type": "password",
            "username": username,
            "password": password,
            "audience": audience,
            "scope": "offline_access",
            "client_id": client_id,
        }
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            response = httpx.post(self.config.auth_url, data=form, timeout=self.config.timeout)
            status = response.status_code
            body = _json(response)
            if response.is_success and isinstance(body, dict) and body.get("access_token"):
                return body
            code = ErrorCode.PARTNER_UNAVAILABLE if status >= 500 else ErrorCode.PARTNER_AUTH_ERROR
            error = PartnerError(code, original=f"HTTP {status}: {error_message_of(body)}")
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="v8", operation="auth.token", direction="outbound", http_method="POST",
                url=self.config.auth_url, status_code=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                request_body=form, response_body=body,
                error_code=error.code if error else "", error_message=error.original if error else "",
            )
        raise error


def _json(response: httpx.Response):
    try:
        return response.json()
    except ValueError:
        return response.text or None
