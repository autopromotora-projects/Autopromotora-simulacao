"""Cliente HTTP da Lotus Mais: token do operador em cache, IntegrationLog e erros normalizados.

As credenciais são as do operador (registry.saved_login): login() troca e-mail/senha pelo token e devolve só um id
de sessão opaco. Erros vêm no formato do NestJS: {"message": str | [str], "error", "statusCode"}.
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
SESSION_EXPIRED = "Sessão da Lotus expirada. Entre novamente com seu e-mail e senha."
# ponytail: a doc não informa a validade do token; um 401 apaga a sessão e o registry entra de novo sozinho.
SESSION_TTL = 6 * 3600


def session_key(session: str) -> str:
    return f"partner:lotus:session:{session}"


def error_from_response(status: int, body) -> PartnerError:
    message = body.get("message") if isinstance(body, dict) else None
    message = "; ".join(map(str, message)) if isinstance(message, list) else (message or "")
    original = f"HTTP {status}: {message or body or ''}".strip()
    if status in (401, 403):
        code = ErrorCode.PARTNER_AUTH_ERROR
    elif status >= 500 or status == 429:
        code = ErrorCode.PARTNER_UNAVAILABLE
    else:
        code = ErrorCode.INVALID_REQUEST
    # A mensagem de validação da Lotus é pt-BR e diz o que corrigir; vale mais que a genérica nos 4xx de negócio.
    return PartnerError(code, original=original, message=message if 400 <= status < 500 and status not in (401, 403)
                        and message else None)


@dataclass(frozen=True)
class LotusConfig:
    api_base_url: str = "https://backoffice-prod-dycyrhjbkq-rj.a.run.app/v1"
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "LotusConfig":
        d = cls()
        return cls(
            api_base_url=env("LOTUS_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("LOTUS_TIMEOUT_SECONDS", default=d.timeout),
        )


class LotusClient:
    def __init__(self, config: LotusConfig):
        self.config = config

    def login(self, email: str, password: str) -> str:
        try:
            data = self._send("auth.signin", "POST", "/auth/signin", {"email": email, "password": password})
        except PartnerError as exc:
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="E-mail ou senha da Lotus inválidos.") from exc
            raise
        if not isinstance(data, dict) or not data.get("token"):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="token ausente",
                               message="E-mail ou senha da Lotus inválidos.")
        session = partner_session_for_login()
        cache.set(session_key(session), data["token"], SESSION_TTL)
        return session

    def request(self, operation: str, method: str, path: str, *, json: Any = None) -> Any:
        session = get_partner_session()
        token = session and cache.get(session_key(session))
        if not token:
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)
        try:
            return self._send(operation, method, path, json, headers={"Authorization": f"Bearer {token}"})
        except PartnerError as exc:
            if exc.code == ErrorCode.PARTNER_AUTH_ERROR:
                cache.delete(session_key(session))
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message=SESSION_EXPIRED) from exc
            raise

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, json=None, headers=None) -> Any:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            response = httpx.request(method, url, json=json, headers=headers, timeout=self.config.timeout)
            status, body = response.status_code, _json(response)
            if response.is_success:
                return body
            error = error_from_response(status, body)
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="lotus", operation=operation, direction="outbound", http_method=method, url=url,
                status_code=status, duration_ms=int((time.monotonic() - started) * 1000),
                request_body=json, response_body=body,
                error_code=error.code if error else "", error_message=error.original if error else "",
            )
        raise error


def dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


def _json(response: httpx.Response):
    if not response.content:
        return None
    try:
        return response.json(parse_float=Decimal)
    except ValueError:
        return response.text
