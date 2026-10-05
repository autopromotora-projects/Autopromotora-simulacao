"""Cliente HTTP do Unno: sessão do usuário (token + operador em cache), IntegrationLog e erros normalizados.

As credenciais são digitadas pelo usuário na página: login() troca client_id/client_secret pelo token, busca o
user_uuid do operador pelo CPF (obrigatório na abertura das solicitações desde 05/10/2026), guarda os dois no
cache e devolve só um id de sessão opaco. O client_secret nunca é gravado.
Erros vêm no envelope {"error": {"code", "message", "correlation_id", "details"}}; o `code` é o contrato.
"""

import re
import time
import uuid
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
SESSION_EXPIRED = "Sessão do Unno expirada. Entre novamente com suas credenciais."
_SAFETY_MARGIN = 300  # renova 5 min antes de expirar

# error.code do Unno -> código normalizado. Não listado: pelo status HTTP (ver error_from_response).
_CODES = {
    "AUTHORIZATION_REQUIRED": ErrorCode.CLIENT_NOT_AUTHORIZED,
    "AUTHORIZATION_UNAVAILABLE": ErrorCode.CLIENT_NOT_AUTHORIZED,
    "MARGIN_NOT_AVAILABLE": ErrorCode.CREDIT_REJECTED,
    "INSTALLMENT_EXCEEDS_MARGIN": ErrorCode.CREDIT_REJECTED,
    "CPF_LOCKED": ErrorCode.CREDIT_REJECTED,
    "CPF_ALREADY_CONTRACTED": ErrorCode.CREDIT_REJECTED,
    "RATE_LIMIT_EXCEEDED": ErrorCode.PARTNER_UNAVAILABLE,
    "QUOTA_EXCEEDED": ErrorCode.PARTNER_UNAVAILABLE,
    "UPSTREAM_ERROR": ErrorCode.PARTNER_UNAVAILABLE,
    "PROVIDER_UNAVAILABLE": ErrorCode.PARTNER_UNAVAILABLE,
    "INTERNAL_ERROR": ErrorCode.PARTNER_UNAVAILABLE,
    "ACCESS_BLOCKED": ErrorCode.PARTNER_AUTH_ERROR,
}


def session_key(session: str) -> str:
    return f"partner:unno:session:{session}"


def logout() -> None:
    if session := get_partner_session():
        cache.delete(session_key(session))


def error_from_response(status: int, body) -> PartnerError:
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    code, message = error.get("code") or "", error.get("message") or str(body or "")
    details = "; ".join(f"{d.get('field')}: {d.get('message')}" for d in error.get("details") or [])
    original = f"HTTP {status}: {code} {message} {details} ({error.get('correlation_id', '')})".strip()
    if code in _CODES:
        normalized = _CODES[code]
    elif status in (401, 403):
        normalized = ErrorCode.PARTNER_AUTH_ERROR
    elif status >= 500 or status == 429:
        normalized = ErrorCode.PARTNER_UNAVAILABLE
    else:
        normalized = ErrorCode.INVALID_REQUEST
    # A mensagem do Unno é pt-BR feita para o consumidor; vale mais que a genérica nos 409/422 de negócio.
    shown = message if status in (409, 422) and error.get("message") else None
    return PartnerError(normalized, original=original, message=shown)


@dataclass(frozen=True)
class UnnoConfig:
    api_base_url: str = "https://gtw.unnotech.com.br/public"
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> "UnnoConfig":
        d = cls()
        return cls(
            api_base_url=env("UNNO_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("UNNO_TIMEOUT_SECONDS", default=d.timeout),
        )


class UnnoClient:
    def __init__(self, config: UnnoConfig):
        self.config = config

    def login(self, client_id: str, client_secret: str, operator_cpf: str) -> str:
        try:
            data = self._send("auth.token", "POST", "/api/v1/auth/token",
                              {"client_id": client_id, "client_secret": client_secret})
        except PartnerError as exc:
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="Client ID ou Client Secret do Unno inválidos.") from exc
            raise
        if not isinstance(data, dict) or not data.get("access_token"):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="token ausente",
                               message="Client ID ou Client Secret do Unno inválidos.")
        token = data["access_token"]
        cpf = re.sub(r"\D", "", operator_cpf or "")
        page = self._send("users.list", "GET", "/api/v1/users", params={"cpf": cpf},
                          headers={"Authorization": f"Bearer {token}"}) or {}
        # A busca por CPF é parcial: só vale o usuário com o CPF exato e ativo.
        user = next((u for u in page.get("content") or [] if u.get("cpf") == cpf and u.get("status") == "ACTIVE"),
                    None)
        if user is None:
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="operador não encontrado",
                               message="Operador não encontrado ou inativo no Unno para o CPF informado.")
        session = partner_session_for_login()
        ttl = max(int(data.get("expires_in") or 3600) - _SAFETY_MARGIN, 60)
        cache.set(session_key(session), {"token": token, "user_uuid": user["user_id"]}, ttl)
        return session

    def session(self, session: str | None = None) -> dict:
        """Dados da sessão. `session` explícito serve às tasks do Celery, que não recebem o header."""
        session = session or get_partner_session()
        if data := session and cache.get(session_key(session)):
            return data
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)

    def request(self, operation: str, method: str, path: str, *, json: Any = None, session: str | None = None) -> Any:
        headers = {"Authorization": f"Bearer {self.session(session)['token']}"}
        if method == "POST":  # toda escrita exige Idempotency-Key; uma nova por chamada (não reenviamos)
            headers["Idempotency-Key"] = str(uuid.uuid4())
        try:
            return self._send(operation, method, path, json, headers=headers)
        except PartnerError as exc:
            if "HTTP 401" in exc.original:  # sem o secret não dá para renovar: pede login de novo
                if session := session or get_partner_session():
                    cache.delete(session_key(session))
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message=SESSION_EXPIRED) from exc
            raise

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, json=None, params=None, headers=None) -> Any:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        status, body, error = None, None, None
        try:
            response = httpx.request(method, url, json=json, params=params, headers=headers,
                                     timeout=self.config.timeout)
            status, body = response.status_code, _json(response)
            if response.is_success:
                return body
            error = error_from_response(status, body)
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
        finally:
            integration_log.record(
                partner="unno", operation=operation, direction="outbound", http_method=method, url=url,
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
