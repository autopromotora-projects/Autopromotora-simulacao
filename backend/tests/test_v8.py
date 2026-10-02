import httpx
import pytest

from core.models import IntegrationLog, PartnerLoginFields
from integrations.base.contract_tests import FgtsAdapterContract
from integrations.base.errors import ErrorCode, PartnerError
from integrations.v8 import mappers
from integrations.v8.client import V8Client, V8Config
from integrations.v8.fake import FEE_TABLES, FakeV8FgtsAdapter, webhook_payload
from integrations.v8.fgts_adapter import V8FgtsAdapter

from .helpers import make_cpf

CONFIG = V8Config(auth_url="https://auth.test/oauth/token", api_base_url="https://api.test", fake_webhook_delay=0)
API = CONFIG.api_base_url
CPF = make_cpf("529982247")
TOKEN = {"access_token": "tok-1", "token_type": "Bearer", "expires_in": 86400, "scope": "offline_access"}
SIMULATION = {"cet": 0.04, "annualCet": 0.54, "availableBalance": 486.17, "emissionAmount": 539.93, "iof": 10.56,
              "tax": 1.8, "tc": 7.4, "totalBalance": 606.99, "totalInstallments": 2, "id": "sim-uuid"}


class V8Harness:
    provider = "bms"

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return {"success": CPF, "fail": make_cpf("111444777"), "unavailable": make_cpf("390533447")}[outcome]

    def arrange(self, outcome, cpf, provider):
        if outcome == "unavailable":
            self.mock.post(f"{API}/fgts/balance").respond(503, json={"message": "Service Unavailable"})
            return
        self.mock.post(f"{API}/fgts/balance").respond(200, json=None)
        self.mock.delete(f"{API}/fgts/balance/cache/{cpf}").respond(json={"message": "ok"})

    def arrange_catalog(self, provider):
        self.mock.get(f"{API}/fgts/simulations/fees/new").respond(json=FEE_TABLES)
        self.mock.post(f"{API}/fgts/simulations").respond(json=SIMULATION)

    def webhook(self, outcome, cpf, provider):
        payload = webhook_payload(make_cpf("900000001") if outcome == "fail" else cpf, provider)
        return "balance", {**payload, "documentNumber": cpf}


class TestV8AdapterContract(FgtsAdapterContract):
    @pytest.fixture
    def adapter(self):
        return V8FgtsAdapter(V8Client(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return V8Harness(respx_mock)


class FakeHarness:
    provider = "cartos"

    def cpf(self, outcome):
        return {"success": CPF, "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}[outcome]

    def arrange(self, outcome, cpf, provider):
        pass

    def arrange_catalog(self, provider):
        pass

    def webhook(self, outcome, cpf, provider):
        return "balance", webhook_payload(cpf, provider)


class TestV8FakeContract(FgtsAdapterContract):
    @pytest.fixture
    def adapter(self):
        return FakeV8FgtsAdapter(CONFIG)

    @pytest.fixture
    def harness(self):
        return FakeHarness()


# --- auth / client -----------------------------------------------------------

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("v8_session")]


def test_timeout_is_partner_unavailable(respx_mock):
    respx_mock.get(f"{API}/x").mock(side_effect=httpx.ConnectTimeout("boom"))
    with pytest.raises(PartnerError) as exc:
        V8Client(CONFIG).request("op", "GET", "/x")
    assert exc.value.code == ErrorCode.PARTNER_UNAVAILABLE


def test_outbound_logs_mask_cpf_and_token(respx_mock):
    respx_mock.post(f"{API}/fgts/balance").respond(json={"solicitacao_id": "abc"})
    V8FgtsAdapter(V8Client(CONFIG)).start_balance_query(CPF, "bms")
    logs = list(IntegrationLog.objects.values_list("request_body", "response_body", "url"))
    assert CPF not in str(logs) and "tok-1" not in str(logs)
    assert {"documentNumber": "529.***.***-25", "provider": "bms"} in [row[0] for row in logs]


# --- adapter specifics / mappers --------------------------------------------

def test_provider_case_is_configurable(respx_mock):
    route = respx_mock.post(f"{API}/fgts/balance").respond(json=None)
    V8FgtsAdapter(V8Client(V8Config(**{**CONFIG.__dict__, "provider_uppercase": True}))).start_balance_query(CPF, "bms")
    assert b'"provider":"BMS"' in route.calls[0].request.content.replace(b" ", b"")


def test_get_balance_result_filters_provider_and_takes_latest(respx_mock):
    respx_mock.get(f"{API}/fgts/balance", params={"search": CPF}).respond(json={"data": [
        {"id": "old", "status": "success", "provider": "bms", "amount": 1, "createdAt": "2025-01-01", "periods": []},
        {"id": "new", "status": "success", "provider": "bms", "amount": 216.92, "createdAt": "2025-04-24",
         "periods": [{"amount": 66.42, "dueDate": "2026-04-01"}]},
        {"id": "other", "status": "success", "provider": "qi", "amount": 9, "createdAt": "2026-01-01", "periods": []},
    ]})
    result = V8FgtsAdapter(V8Client(CONFIG)).get_balance_result(CPF, "bms")
    assert result.external_id == "new" and str(result.amount) == "216.92"


def test_fee_tables_only_active_and_rates_in_percent(respx_mock):
    respx_mock.get(f"{API}/fgts/simulations/fees/new").respond(json=FEE_TABLES)
    tables = V8FgtsAdapter(V8Client(CONFIG)).list_fee_tables("bms")
    assert [t.label for t in tables] == ["milhas", "turbo"]
    assert str(tables[0].monthly_rate) == "1.8" and str(round(tables[0].annual_rate, 2)) == "23.87" and tables[0].is_default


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


# --- login na página ---------------------------------------------------------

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


def test_api_login_shares_session_between_partners(api, v8_fake, settings, monkeypatch):
    settings.ENABLED_PARTNERS = ["v8", "presenca"]
    monkeypatch.setenv("PRESENCA_USE_FAKE", "true")
    assert all(p["requires_login"] for p in api.get("/api/partners/?product=clt").json())
    [v8] = [p for p in api.get("/api/partners/?product=clt").json() if p["slug"] == "v8"]
    assert [f["name"] for f in v8["login_fields"]] == ["client_id", "audience"]
    missing = api.post("/api/partners/v8/login/", {"login": "u", "senha": "x"}, content_type="application/json")
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "LOGIN_FIELDS_REQUIRED"
    creds = {"login": "u", "client_id": "cid", "audience": "aud"}
    bad = api.post("/api/partners/v8/login/", {**creds, "senha": "errada"}, content_type="application/json")
    assert bad.status_code == 502 and bad.json()["error"]["code"] == "PARTNER_AUTH_ERROR"
    assert not PartnerLoginFields.objects.exists()  # login recusado não grava nada
    api.post("/api/partners/v8/login/", {**creds, "senha": "x"}, content_type="application/json")
    assert PartnerLoginFields.objects.get(username="u").fields == {"client_id": "cid", "audience": "aud"}
    # próximos logins: só login e senha
    session = api.post("/api/partners/v8/login/", {"login": "u", "senha": "x"}, content_type="application/json").json()["session"]
    api.defaults["HTTP_X_PARTNER_SESSION"] = session
    again = api.post("/api/partners/presenca/login/", {"login": "u", "senha": "x"}, content_type="application/json")
    assert again.json()["session"] == session
