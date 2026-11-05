"""Cliente HTTP do Banco Prata: token do operador em cache, IntegrationLog e erros normalizados.

Mesmo desenho da Lotus: login() troca e-mail/senha pelo token (POST /users/login -> data.token) e devolve só um id
de sessão opaco. Erros vêm como {"error": {"message": str, "errors": {...}}}.
"""

import re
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
SESSION_EXPIRED = "Sessão do Banco Prata expirada. Entre novamente com seu e-mail e senha."
# ponytail: validade do token não documentada; um 401 apaga a sessão e o registry entra de novo sozinho.
SESSION_TTL = 6 * 3600


def session_key(session: str) -> str:
    return f"partner:prata:session:{session}"


def error_message(body) -> str:
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    fields = error.get("errors")
    if isinstance(fields, dict) and all(isinstance(v, list) for v in fields.values()) and fields:
        return " ".join(str(m) for v in fields.values() for m in v)  # validação 422: lista campo a campo
    return str(error.get("message") or "")


def error_from_response(status: int, body) -> PartnerError:
    message = error_message(body)
    original = f"HTTP {status}: {message or body or ''}".strip()
    if status in (401, 403):
        return PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=original)
    if status >= 500 or status == 429:
        return PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=original)
    # As mensagens da Prata são pt-BR e dizem o que corrigir ("parcela menor que o mínimo de R$ 80,00").
    return PartnerError(ErrorCode.INVALID_REQUEST, original=original, message=message or None)


@dataclass(frozen=True)
class PrataConfig:
    api_base_url: str = "https://api.bancoprata.com.br/v1"
    timeout: float = 30.0
    # Saída por proxy (ex.: http://usuario:senha@proxy.geonode.io:9000) quando o Cloudflare da Prata barra o IP
    # do servidor. O TLS vai de ponta a ponta (CONNECT): o proxy não vê senha, token nem CPF.
    proxy: str | None = None

    @classmethod
    def from_env(cls) -> "PrataConfig":
        d = cls()
        return cls(
            api_base_url=env("PRATA_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("PRATA_TIMEOUT_SECONDS", default=d.timeout),
            proxy=env("PRATA_PROXY_URL", default="") or None,
        )


class PrataClient:
    def __init__(self, config: PrataConfig):
        self.config = config

    def login(self, email: str, password: str) -> str:
        try:
            body = self._send("auth.login", "POST", "/users/login", {"email": email, "password": password})
        except PartnerError as exc:
            original = exc.original or ""
            if original.startswith("HTTP 403"):
                # 403 em HTML é o Cloudflare barrando o IP; 403 em JSON é a Prata (ex.: antifraude pendente).
                cloudflare = any(s in original.lower() for s in ("cloudflare", "just a moment", "<html"))
                prata_msg = re.sub(r"<[^>]+>", " ", original.removeprefix("HTTP 403:")).split()
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=original,
                                   message="O Banco Prata bloqueou o acesso a partir deste servidor (HTTP 403). "
                                           "Peça à Prata a liberação do IP." if cloudflare or not prata_msg
                                   else " ".join(prata_msg)) from exc
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="E-mail ou senha do Banco Prata inválidos.") from exc
            raise
        token = ((body or {}).get("data") or {}).get("token") if isinstance(body, dict) else None
        if not token:
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="token ausente",
                               message="E-mail ou senha do Banco Prata inválidos.")
        session = partner_session_for_login()
        cache.set(session_key(session), token, SESSION_TTL)
        return session

    def request(self, operation: str, method: str, path: str, *, params=None, json: Any = None) -> Any:
        """Devolve o campo data da resposta."""
        session = get_partner_session()
        token = session and cache.get(session_key(session))
        if not token:
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)
        try:
            body = self._send(operation, method, path, json, params=params,
                              headers={"Authorization": f"Bearer {token}"})
        except PartnerError as exc:
            if exc.code == ErrorCode.PARTNER_AUTH_ERROR:
                cache.delete(session_key(session))
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message=SESSION_EXPIRED) from exc
            raise
        return body.get("data") if isinstance(body, dict) else None

    # ponytail: um httpx.Client por chamada (sem pool); compartilhar um Client se o volume exigir.
    def _send(self, operation, method, path, json=None, params=None, headers=None) -> Any:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            with httpx.Client(proxy=self.config.proxy, timeout=self.config.timeout) as http:
                try:
                    response = http.request(method, url, json=json, params=params, headers=headers)
                except httpx.ProxyError:
                    # O proxy falhou antes de chegar à Prata (ex.: nó rotativo fora do ar): repetir é seguro.
                    response = http.request(method, url, json=json, params=params, headers=headers)
            status, body = response.status_code, _json(response)
            if response.is_success:
                return body
            error = error_from_response(status, body)
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="prata", operation=operation, direction="outbound", http_method=method, url=url,
                status_code=status, duration_ms=int((time.monotonic() - started) * 1000),
                request_body=json if json is not None else params, response_body=body,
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
