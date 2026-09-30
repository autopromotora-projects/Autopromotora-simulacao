"""Cliente HTTP da Presença Bank: sessão do usuário (JWT em cache), IntegrationLog e erros normalizados.

As credenciais são digitadas pelo usuário na página: login() troca login/senha pelo JWT, guarda o JWT no
cache e devolve só um id de sessão opaco. A senha nunca é gravada.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import environ
import httpx
from django.core.cache import cache

from core import integration_log
from core.correlation import get_partner_session, partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError

env = environ.Env()
SESSION_EXPIRED = "Sessão da Presença expirada. Entre novamente com seu login."
_SAFETY_MARGIN = 300  # renova 5 min antes de expirar

# Códigos genéricos da Presença (campo `code` ou `errorCodes`) -> código normalizado.
# Não listado: UNKNOWN (inclui NAO_CATEGORIZADO e ERRO_INTERNO).
_TRANSIENT = {"LIMITE_CONSULTAS_DIARIO_PARCEIRO", "RATE_LIMIT_REQUISICOES", "CONSULTA_JA_PENDENTE",
              "CONSULTA_EM_PROCESSAMENTO", "FALHA_INTEGRACAO_PARCEIRO"}
_INVALID = {"DADOS_TERMO_INCONSISTENTES", "DADOS_CADASTRAIS_INVALIDOS", "CONSULTA_MARGEM_NAO_REALIZADA",
            "PRODUTO_TABELA_INCOMPATIVEL", "TABELA_NAO_ENCONTRADA_OU_INATIVA", "DATA_ADMISSAO_INVALIDA",
            "DADOS_BANCARIOS_NAO_PERMITIDOS"}
_REJECTED = {"ELEGIBILIDADE_PRELIMINAR_REPROVADA", "CONSULTA_RECENTE_COM_ERRO", "CPF_NAO_ENCONTRADO_DATAPREV",
             "VINCULO_NAO_ENCONTRADO", "MARGEM_OU_VALOR_INSUFICIENTE", "PRAZO_NAO_PERMITIDO",
             "TEMPO_VINCULO_INSUFICIENTE", "IDADE_FORA_DO_LIMITE", "REPRESENTANTE_LEGAL_INVALIDO",
             "BENEFICIO_NAO_ELEGIVEL", "LOCALIZACAO_NAO_PERMITIDA", "EMPRESA_NAO_ELEGIVEL",
             "ATIVIDADE_ECONOMICA_NAO_PERMITIDA", "REGIME_TRIBUTARIO_NAO_PERMITIDO", "REPROVADO_POLITICA_CREDITO",
             "PROPOSTA_NAO_ELEGIVEL", "LIMITE_PROPOSTA_POR_CPF"}


def session_key(session: str) -> str:
    return f"partner:presenca:session:{session}"


def logout() -> None:
    """Apaga o token da sessão atual (vale para o modo real e o fake, que usam a mesma chave)."""
    if session := get_partner_session():
        cache.delete(session_key(session))


def code_of(presenca_code: str | None) -> ErrorCode:
    if presenca_code in _TRANSIENT:
        return ErrorCode.PARTNER_UNAVAILABLE
    if presenca_code in _INVALID:
        return ErrorCode.INVALID_REQUEST
    if presenca_code in _REJECTED:
        return ErrorCode.CREDIT_REJECTED
    if presenca_code == "TERMO_INVALIDO_OU_AUSENTE":
        return ErrorCode.CLIENT_NOT_AUTHORIZED
    if presenca_code == "ACESSO_BLOQUEADO_TENANT":
        return ErrorCode.PARTNER_AUTH_ERROR
    return ErrorCode.UNKNOWN


def error_from_response(status: int, body) -> PartnerError:
    codes, message = [], str(body or "")
    if isinstance(body, dict):
        codes = [body["code"]] if body.get("code") else list(body.get("errorCodes") or [])
        message = "; ".join(map(str, body.get("errors") or [])) or str(body.get("message") or body.get("result") or "")
    original = f"HTTP {status}: {' '.join(codes)} {message}".strip()
    if status in (401, 403):
        return PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=original)
    if status >= 500 or status == 429:
        return PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=original)
    return PartnerError(code_of(codes[0]) if codes else ErrorCode.INVALID_REQUEST, original=original)


@dataclass(frozen=True)
class PresencaConfig:
    api_base_url: str = "https://presenca-bank-api.azurewebsites.net"
    # VERIFICAR COM PRESENÇA: a collection usa "superuser" no header tenant-id do aceite do termo.
    tenant_id: str = "superuser"
    timeout: float = 30.0
    use_fake: bool = False

    @classmethod
    def from_env(cls) -> "PresencaConfig":
        d = cls()
        return cls(
            api_base_url=env("PRESENCA_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            tenant_id=env("PRESENCA_TENANT_ID", default=d.tenant_id),
            timeout=env.float("PRESENCA_TIMEOUT_SECONDS", default=d.timeout),
            use_fake=env.bool("PRESENCA_USE_FAKE", default=False),
        )


class PresencaClient:
    def __init__(self, config: PresencaConfig):
        self.config = config

    def login(self, login: str, password: str) -> str:
        try:
            body = self._send("auth.login", "POST", "/login", {"login": login, "senha": password})
        except PartnerError as exc:
            if exc.code in (ErrorCode.INVALID_REQUEST, ErrorCode.PARTNER_AUTH_ERROR):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original,
                                   message="Login ou senha da Presença inválidos.") from exc
            raise
        if not isinstance(body, dict) or not body.get("token"):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=f"login sem token: {body!r}")
        ttl = 3600
        if expire_at := body.get("expireAt"):
            ttl = int((datetime.fromisoformat(expire_at.replace("Z", "+00:00"))
                       - datetime.now(timezone.utc)).total_seconds())
        session = partner_session_for_login()
        cache.set(session_key(session), body["token"], max(ttl - _SAFETY_MARGIN, 60))
        return session

    def request(self, operation: str, method: str, path: str, *, json: Any = None,
                headers: dict | None = None) -> Any:
        session = get_partner_session()
        token = session and cache.get(session_key(session))
        if not token:
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)
        try:
            return self._send(operation, method, path, json, {**(headers or {}), "Authorization": f"Bearer {token}"})
        except PartnerError as exc:
            if "HTTP 401" not in exc.original:
                raise
            # Sem a senha não dá para renovar: encerra a sessão e pede login de novo.
            cache.delete(session_key(session))
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=exc.original, message=SESSION_EXPIRED) from exc

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, json, headers=None) -> Any:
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
                partner="presenca", operation=operation, direction="outbound", http_method=method, url=url,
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
