"""Cliente HTTP do C6 Bank (Marketplace, Manual API V30): sessão do operador em cache, IntegrationLog e erros.

login() troca usuário/senha pelo token (POST /auth/token, form-urlencoded) e guarda no cache, junto com o código do
digitador e o CPF do certificado, que a inclusão da proposta exige. O token vai no header Authorization sem "Bearer".
Cada rota tem o próprio Accept (application/vnd.c6bank_<operação>_vN+json).
"""

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import environ
import httpx
from django.core.cache import cache

from core import integration_log
from core.correlation import get_partner_session, partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError

env = environ.Env()
SESSION_EXPIRED = "Sessão do C6 expirada. Entre novamente com seu login."
_SAFETY_MARGIN = 60  # o token dura ~20 min (expires_in_seconds=1199)


def session_key(session: str) -> str:
    return f"partner:c6:session:{session}"


def _message(body) -> str:
    """O manual não documenta o corpo de erro: junta as mensagens que encontrar."""
    if not isinstance(body, dict):
        return str(body or "")
    items = body.get("details") or body.get("errors") or []
    parts = [str(i.get("message") or i.get("description") or i) if isinstance(i, dict) else str(i) for i in items]
    return "; ".join(filter(None, [str(body.get("message") or ""), *parts])) or str(body)


def error_from_response(status: int, body) -> PartnerError:
    message = _message(body)
    original = f"HTTP {status}: {message}"
    if status in (401, 403):
        return PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=original)
    if status >= 500 or status == 429:
        return PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=original)
    # 4xx de regra de negócio: a mensagem do C6 é o que o operador precisa para corrigir a proposta.
    return PartnerError(ErrorCode.INVALID_REQUEST, original=original, message=message or None)


@dataclass(frozen=True)
class C6Config:
    api_base_url: str = "https://marketplace-proposal-service-api-p.c6bank.info"
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "C6Config":
        d = cls()
        return cls(
            api_base_url=env("C6_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("C6_TIMEOUT_SECONDS", default=d.timeout),
        )


class C6Client:
    def __init__(self, config: C6Config):
        self.config = config

    def login(self, login: str, password: str, typist_code: str, certificate_cpf: str) -> str:
        try:
            body = self._send("auth.login", "POST", "/auth/token", data={"username": login, "password": password})
        except PartnerError as exc:
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="Usuário ou senha do C6 inválidos.") from exc
            raise
        if not isinstance(body, dict) or not body.get("access_token"):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="login sem access_token",
                               message="Usuário ou senha do C6 inválidos.")
        ttl = int(body.get("expires_in_seconds") or 1199) - _SAFETY_MARGIN
        session = partner_session_for_login()
        cache.set(session_key(session), {"token": body["access_token"], "typist_code": typist_code,
                                         "certificate_cpf": certificate_cpf}, max(ttl, 60))
        return session

    def session(self) -> dict:
        session = get_partner_session()
        if data := session and cache.get(session_key(session)):
            return data
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)

    def request(self, operation: str, path: str, accept: str, json: Any) -> Any:
        """POST autenticado. `accept`: o meio do Accept, ex.: "authorization_status_v1"."""
        token = self.session()["token"]
        headers = {"Authorization": token, "Accept": f"application/vnd.c6bank_{accept}+json"}
        try:
            return self._send(operation, "POST", path, json=json, headers=headers)
        except PartnerError as exc:
            if "HTTP 401" not in exc.original:
                raise
            # O registry entra de novo com o login salvo e repete a chamada uma vez.
            cache.delete(session_key(get_partner_session()))
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original, message=SESSION_EXPIRED) from exc

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, *, json=None, data=None, headers=None) -> Any:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            response = httpx.request(method, url, json=json, data=data, headers=headers, timeout=self.config.timeout)
            status, body = response.status_code, _json(response)
            if response.is_success:
                return body
            error = error_from_response(status, body)
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="c6", operation=operation, direction="outbound", http_method=method, url=url,
                status_code=status, duration_ms=int((time.monotonic() - started) * 1000),
                request_body=json if data is None else data, response_body=body,  # mascarados pelo record
                error_code=error.code if error else "", error_message=error.original if error else "",
            )
        raise error


def _json(response: httpx.Response):
    if not response.content:
        return None
    try:
        return response.json(parse_float=Decimal)
    except ValueError:
        return response.text
