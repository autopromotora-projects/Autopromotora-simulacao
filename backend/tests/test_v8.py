import httpx
import pytest

from core.models import IntegrationLog
from integrations.base.errors import ErrorCode, PartnerError
from integrations.v8 import mappers
from integrations.v8.client import V8Client, V8Config

from .helpers import make_cpf

CONFIG = V8Config(auth_url="https://auth.test/oauth/token", api_base_url="https://api.test")
API = CONFIG.api_base_url
CPF = make_cpf("529982247")
TOKEN = {"access_token": "tok-1", "token_type": "Bearer", "expires_in": 86400, "scope": "offline_access"}
# --- auth / client -----------------------------------------------------------

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("v8_session")]


def test_timeout_is_partner_unavailable(respx_mock):
    respx_mock.get(f"{API}/x").mock(side_effect=httpx.ConnectTimeout("boom"))
    with pytest.raises(PartnerError) as exc:
        V8Client(CONFIG).request("op", "GET", "/x")
    assert exc.value.code == ErrorCode.PARTNER_UNAVAILABLE


def test_outbound_logs_mask_cpf_and_token(respx_mock):
    respx_mock.post(f"{API}/x").respond(json={})
    V8Client(CONFIG).request("op", "POST", "/x", json={"documentNumber": CPF, "provider": "qi"})
    logs = list(IntegrationLog.objects.values_list("request_body", "response_body", "url"))
    assert CPF not in str(logs) and "tok-1" not in str(logs)
    assert {"documentNumber": "529.***.***-25", "provider": "qi"} in [row[0] for row in logs]


# --- adapter specifics / mappers --------------------------------------------

@pytest.mark.parametrize("message,code", [
    ("Instituição Fiduciária não possui autorização do Trabalhador para Operação Fiduciária.",
     ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("Trabalhador não possui adesão ao saque aniversário", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("Cliente sem saldo disponível", ErrorCode.INSUFFICIENT_BALANCE),
    ("algo estranho", ErrorCode.UNKNOWN),
])
def test_code_from_message(message, code):
    assert mappers.code_from_message(message) == code


@pytest.mark.parametrize("status,code", [(400, ErrorCode.INVALID_REQUEST), (401, ErrorCode.PARTNER_AUTH_ERROR),
                                         (500, ErrorCode.PARTNER_UNAVAILABLE), (429, ErrorCode.PARTNER_UNAVAILABLE)])
def test_error_from_response_by_status(status, code):
    error = mappers.error_from_response(status, {"message": "x"})
    assert error.code == code and error.message  # mensagem pt-BR pronta, original preservado
    assert "x" in error.original


# --- login ---------------------------------------------------------

def test_page_login_token_is_used_and_401_ends_session(respx_mock):
    from django.core.cache import cache

    from core.correlation import set_partner_session
    from integrations.v8.auth import session_key

    auth = respx_mock.post(CONFIG.auth_url).respond(json={**TOKEN, "access_token": "tok-user"})
    session = V8Client(CONFIG).auth.login("user@x.com", "s3nh4", "cid-user", "aud-user")
    form = auth.calls[0].request.content.decode()
    assert "grant_type=password" in form and "scope=offline_access" in form and "username=user%40x.com" in form
    assert "client_id=cid-user" in form and "audience=aud-user" in form
    assert "s3nh4" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))
    set_partner_session(session)
    api = respx_mock.get(f"{API}/x").mock(side_effect=[httpx.Response(200, json={}), httpx.Response(401)])
    V8Client(CONFIG).request("op", "GET", "/x")
    assert api.calls[0].request.headers["Authorization"] == "Bearer tok-user"
    with pytest.raises(PartnerError) as exc:
        V8Client(CONFIG).request("op", "GET", "/x")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "expirada" in exc.value.message
    assert cache.get(session_key(session)) is None and auth.call_count == 1  # não tenta renovar sozinho


def test_page_login_rejected(respx_mock):
    respx_mock.post(CONFIG.auth_url).respond(403, json={"error_description": "Wrong email or password."})
    with pytest.raises(PartnerError) as exc:
        V8Client(CONFIG).auth.login("user@x.com", "x", "cid", "aud")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "inválidos" in exc.value.message
    log = IntegrationLog.objects.get(operation="auth.token")
    assert log.request_body["password"] == "***" and "Wrong email" in log.error_message


def test_without_session_asks_login():
    from core.correlation import set_partner_session

    set_partner_session(None)
    with pytest.raises(PartnerError) as exc:
        V8Client(CONFIG).request("op", "GET", "/x")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "expirada" in exc.value.message
