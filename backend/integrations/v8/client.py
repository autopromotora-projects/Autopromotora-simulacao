"""Cliente HTTP da V8: bearer token da sessão do usuário, IntegrationLog e erros normalizados."""

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import environ
import httpx

from core import integration_log
from integrations.base.errors import ErrorCode, PartnerError

from .auth import SESSION_EXPIRED, V8Auth, logout
from .mappers import error_from_response

env = environ.Env()


@dataclass(frozen=True)
class V8Config:
    # VERIFICAR COM V8: a doc de auth usa api.v8digital.com; as demais rotas usam bff.v8sistema.com.
    auth_url: str = "https://api.v8digital.com/oauth/token"
    api_base_url: str = "https://bff.v8sistema.com"
    timeout: float = 30.0
    webhook_secret: str = ""
    use_fake: bool = False
    provider_uppercase: bool = False
    fake_webhook_delay: int = 3

    @classmethod
    def from_env(cls) -> "V8Config":
        d = cls()
        return cls(
            auth_url=env("V8_AUTH_URL", default=d.auth_url),
            api_base_url=env("V8_API_BASE_URL", default=d.api_base_url).rstrip("/"),
            timeout=env.float("V8_TIMEOUT_SECONDS", default=d.timeout),
            webhook_secret=env("V8_WEBHOOK_SECRET", default=""),
            use_fake=env.bool("V8_USE_FAKE", default=False),
            provider_uppercase=env.bool("V8_PROVIDER_UPPERCASE", default=False),
            fake_webhook_delay=env.int("V8_FAKE_WEBHOOK_DELAY_SECONDS", default=d.fake_webhook_delay),
        )


class V8Client:
    def __init__(self, config: V8Config):
        self.config = config
        self.auth = V8Auth(config)

    def request(self, operation: str, method: str, path: str, *, json: Any = None, params: dict | None = None) -> Any:
        response = self._send(operation, method, path, json, params, self.auth.token())
        if response.status_code == 401:  # token revogado/expirado: sem a senha não dá para renovar, pede login de novo
            logout()
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="HTTP 401", message=SESSION_EXPIRED)
        body = _json(response)
        if not response.is_success:
            raise error_from_response(response.status_code, body)
        return body

    # ponytail: httpx.request sem pool de conexões; usar um httpx.Client compartilhado se o volume exigir.
    def _send(self, operation, method, path, json, params, token) -> httpx.Response:
        url = f"{self.config.api_base_url}{path}"
        started = time.monotonic()
        response, error = None, None
        try:
            response = httpx.request(
                method, url, json=json, params=params, timeout=self.config.timeout,
                headers={"Authorization": f"Bearer {token}"},
            )
            return response
        except httpx.HTTPError as exc:
            error = PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=repr(exc))
            raise error from exc
        finally:
            body = _json(response) if response is not None else None
            failed = error or (response is not None and not response.is_success and error_from_response(response.status_code, body))
            integration_log.record(
                partner="v8", operation=operation, direction="outbound", http_method=method,
                url=str(response.request.url) if response is not None else url,
                status_code=response.status_code if response is not None else None,
                duration_ms=int((time.monotonic() - started) * 1000),
                request_body=json, response_body=body,
                error_code=failed.code if failed else "", error_message=failed.original if failed else "",
            )


def _json(response: httpx.Response):
    if not response.content:
        return None
    try:
        return response.json(parse_float=Decimal)
    except ValueError:
        return response.text
