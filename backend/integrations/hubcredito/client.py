"""Cliente HTTP da Hub de Crédito: sessão do usuário (token + loja em cache), IntegrationLog e erros normalizados.

As credenciais são digitadas pelo usuário na página: login() troca usuário/senha pelo token, guarda token e loja
no cache e devolve só um id de sessão opaco. A senha nunca é gravada.
Toda resposta vem no envelope {"value", "hasSuccess", "hasError", "errors", "httpStatusCode"}.
"""

import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

import environ
import httpx
from django.core.cache import cache

from core import integration_log
from core.correlation import get_partner_session, partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError

env = environ.Env()
SESSION_EXPIRED = "Sessão da Hub de Crédito expirada. Entre novamente com seu login."
_SAFETY_MARGIN = 300  # renova 5 min antes de expirar

# Trecho da mensagem (minúsculo) -> código normalizado. Primeiro que casar vence.
# ponytail: heurística por substring; a Hub só devolve texto em "errors".
_MESSAGE_CODES = [
    ("adesão", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("não possui autorização", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("não autorizad", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("saldo insuficiente", ErrorCode.INSUFFICIENT_BALANCE),
    ("sem saldo", ErrorCode.INSUFFICIENT_BALANCE),
    ("não possui saldo", ErrorCode.INSUFFICIENT_BALANCE),
    ("valor mínimo", ErrorCode.INSUFFICIENT_BALANCE),
]


def session_key(session: str) -> str:
    return f"partner:hubcredito:session:{session}"


def logout() -> None:
    if session := get_partner_session():
        cache.delete(session_key(session))


def error_from_response(status: int, body) -> PartnerError:
    message = "; ".join(map(str, body.get("errors") or [])) if isinstance(body, dict) else str(body or "")
    original = f"HTTP {status}: {message}"
    if status in (401, 403):
        return PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=original)
    if status >= 500 or status == 429:
        return PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=original)
    lowered = message.lower()
    code = next((c for needle, c in _MESSAGE_CODES if needle in lowered), ErrorCode.INVALID_REQUEST)
    return PartnerError(code, original=original)


def session_from_login(value: dict) -> dict:
    """Resposta do POST /Login -> dados guardados na sessão. Usa a primeira loja ativa."""
    # ponytail: primeira loja ativa; virar campo do login se algum usuário tiver mais de uma loja.
    lojas = value.get("lojasAtivas") or []
    if not lojas:
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="login sem lojasAtivas",
                           message="Usuário da Hub de Crédito sem loja ativa.")
    return {"token": value["token"]["accessToken"], "loja_id": lojas[0]["lojaId"],
            "lojista_id": value.get("lojistaId")}


def _ttl(token: dict) -> int:
    try:  # "2025-08-08 13:45:58" -> "2025-08-08 14:45:58", sem fuso: usa a diferença
        fmt = "%Y-%m-%d %H:%M:%S"
        seconds = (datetime.strptime(token["expiration"], fmt) - datetime.strptime(token["created"], fmt)).seconds
    except (KeyError, TypeError, ValueError):
        seconds = 3600
    return max(seconds - _SAFETY_MARGIN, 60)


@dataclass(frozen=True)
class HubCreditoConfig:
    api_base_url: str = "https://api.hubcredito.com.br/api"
    timeout: float = 60.0
    use_fake: bool = False

    @classmethod
    def from_env(cls) -> "HubCreditoConfig":
        d = cls()
        return cls(
            api_base_url=env("HUBCREDITO_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("HUBCREDITO_TIMEOUT_SECONDS", default=d.timeout),
            use_fake=env.bool("HUBCREDITO_USE_FAKE", default=False),
        )


class HubCreditoClient:
    def __init__(self, config: HubCreditoConfig):
        self.config = config

    def login(self, login: str, password: str) -> str:
        try:
            value = self._send("auth.login", "POST", "/Login",
                               {"userName": login, "password": password, "grantTypes": "password"})
        except PartnerError as exc:
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="Usuário ou senha da Hub de Crédito inválidos.") from exc
            raise
        if not isinstance(value, dict) or not (value.get("token") or {}).get("accessToken"):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="login sem token",
                               message="Usuário ou senha da Hub de Crédito inválidos.")
        session = partner_session_for_login()
        cache.set(session_key(session), session_from_login(value), _ttl(value["token"]))
        return session

    def session(self) -> dict:
        session = get_partner_session()
        if data := session and cache.get(session_key(session)):
            return data
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)

    def request(self, operation: str, method: str, path: str, *, json: Any = None, params: dict | None = None) -> Any:
        """Devolve o `value` do envelope."""
        token = self.session()["token"]
        try:
            return self._send(operation, method, path, json, params, {"Authorization": f"Bearer {token}"})
        except PartnerError as exc:
            if "HTTP 401" not in exc.original:
                raise
            # Sem a senha não dá para renovar: encerra a sessão e pede login de novo.
            logout()
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original, message=SESSION_EXPIRED) from exc

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, json, params=None, headers=None) -> Any:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            response = httpx.request(method, url, json=json, params=params, headers=headers,
                                     timeout=self.config.timeout)
            status, body = response.status_code, _json(response)
            failed = isinstance(body, dict) and body.get("hasError")
            if response.is_success and not failed:
                return body.get("value") if isinstance(body, dict) else body
            error = error_from_response(status if not response.is_success else 400, body)
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="hubcredito", operation=operation, direction="outbound", http_method=method, url=url,
                status_code=status, duration_ms=int((time.monotonic() - started) * 1000),
                request_body=json, response_body=body,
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
