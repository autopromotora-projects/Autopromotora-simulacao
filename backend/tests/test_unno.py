import json
from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache

from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract, consult_request
from integrations.base.contract_tests import FgtsAdapterContract
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import BalanceStatus, CltSimulationRequest, SimulationRequest
from integrations.unno import clt_adapter
from integrations.unno.client import UnnoClient, UnnoConfig, session_key
from integrations.unno.clt_adapter import UnnoCltAdapter
from integrations.unno.fgts_adapter import UnnoFgtsAdapter

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = UnnoConfig(api_base_url="https://unno.test/public")
API = f"{CONFIG.api_base_url}/api/v1"
CPFS = {"success": make_cpf("529982247"), "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}
APP_ID = "3f6a1b2c-8d4e-4f10-9a7b-2c5e6d8f0a13"


def error(code, status_message="erro"):
    return {"error": {"code": code, "message": status_message, "correlation_id": "req_1"}}


@pytest.fixture(autouse=True)
def session():
    cache.set(session_key("env"), {"token": "tok-1", "user_uuid": "op-1"}, 3600)
    set_partner_session("env")


# --- FGTS ----------------------------------------------------------------------

def fgts_offer(offer_id, net, total, expires="2099-01-01T00:00:00Z"):
    return {"offer_id": offer_id, "source": "J17", "table_name": "FGTS 1.79", "status": "AVAILABLE",
            "net_amount": net, "total_amount": total, "gross_amount": net + 100, "iof": 20, "tc_value": 60,
            "monthly_interest_rate": 1.79, "annual_interest_rate": 23.71, "cet_monthly": 1.85, "cet_annual": 24.6,
            "installments": [{"due_date": "2027-04-01", "amount": total / 2}, {"due_date": "2028-04-01",
                                                                               "amount": total / 2}],
            "expires_at": expires}


FGTS_APP = {"application_id": APP_ID, "status": "OFFERS_AVAILABLE", "quotes_pending": 0,
            "offers": [fgts_offer("of_1", 3000, 4000), fgts_offer("of_2", 3400, 4200)]}


class UnnoFgtsHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome, cpf, provider):
        create = self.mock.post(f"{API}/fgts/applications")
        if outcome == "unavailable":
            create.respond(503, json=error("UPSTREAM_ERROR"))
            return
        create.respond(202, json={"application_id": APP_ID, "status": "QUOTING", "offers": []})
        if outcome == "fail":
            self.mock.get(f"{API}/fgts/applications/{APP_ID}/status").respond(
                json={"application_id": APP_ID, "status": "NO_OFFERS", "quotes_pending": 0})
            self.mock.get(f"{API}/fgts/applications/{APP_ID}").respond(json={
                "application_id": APP_ID, "status": "NO_OFFERS", "offers": [],
                "quotes": [{"source": "J17", "status": "NO_OFFER", "reason": "Saldo FGTS insuficiente para antecipação."}]})
            return
        self.mock.get(f"{API}/fgts/applications/{APP_ID}/status").respond(
            json={"application_id": APP_ID, "status": "OFFERS_AVAILABLE", "quotes_pending": 0, "offers_count": 2})
        self.mock.get(f"{API}/fgts/applications/{APP_ID}").respond(json=FGTS_APP)

    def arrange_catalog(self, provider):
        pass

    def webhook(self, outcome, cpf, provider):
        raise AssertionError("Unno não tem webhook")


class TestUnnoFgtsContract(FgtsAdapterContract):
    @pytest.fixture
    def adapter(self):
        return UnnoFgtsAdapter(UnnoClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return UnnoFgtsHarness(respx_mock)


def test_fgts_polling_uses_stashed_session_and_picks_best_offer(respx_mock):
    UnnoFgtsHarness(respx_mock).arrange("success", CPFS["success"], None)
    adapter = UnnoFgtsAdapter(UnnoClient(CONFIG))
    started = adapter.start_balance_query(CPFS["success"], None)
    sent = respx_mock.calls[-1].request
    assert json.loads(sent.content) == {"customer": {"cpf": CPFS["success"]}, "user_uuid": "op-1"}
    assert sent.headers["Authorization"] == "Bearer tok-1" and sent.headers["Idempotency-Key"]

    set_partner_session("")  # a task do Celery não recebe o header da sessão
    balance = adapter.get_balance_result(CPFS["success"], None)
    assert balance.status == BalanceStatus.SUCCESS and balance.amount == 4200 and balance.external_id == APP_ID

    set_partner_session("env")
    result = adapter.simulate(SimulationRequest(CPFS["success"], None, APP_ID, "unno", Decimal(0), ()))
    assert result.external_id == "of_2" and result.available_balance == 3400 and result.total_installments == 2
    assert CPFS["success"] not in str(list(IntegrationLog.objects.values_list("request_body", "response_body")))


def test_fgts_waits_while_quotes_pending_and_rejects_expired_offers(respx_mock):
    UnnoFgtsHarness(respx_mock).arrange("success", CPFS["success"], None)
    respx_mock.get(f"{API}/fgts/applications/{APP_ID}/status").respond(
        json={"application_id": APP_ID, "status": "OFFERS_AVAILABLE", "quotes_pending": 1})
    adapter = UnnoFgtsAdapter(UnnoClient(CONFIG))
    adapter.start_balance_query(CPFS["success"], None)
    assert adapter.get_balance_result(CPFS["success"], None).status == BalanceStatus.PENDING

    respx_mock.get(f"{API}/fgts/applications/{APP_ID}").respond(
        json={**FGTS_APP, "offers": [fgts_offer("of_1", 3000, 4000, expires="2020-01-01T00:00:00Z")]})
    with pytest.raises(PartnerError) as exc:
        adapter.simulate(SimulationRequest(CPFS["success"], None, APP_ID, "unno", Decimal(0), ()))
    assert exc.value.code == ErrorCode.INVALID_REQUEST


def test_fgts_fail_maps_reason_to_code(respx_mock):
    UnnoFgtsHarness(respx_mock).arrange("fail", CPFS["fail"], None)
    adapter = UnnoFgtsAdapter(UnnoClient(CONFIG))
    adapter.start_balance_query(CPFS["fail"], None)
    assert adapter.get_balance_result(CPFS["fail"], None).error_code == ErrorCode.INSUFFICIENT_BALANCE


# --- Login ---------------------------------------------------------------------

def test_login_stores_token_and_operator(respx_mock):
    set_partner_session("")
    respx_mock.post(f"{API}/auth/token").respond(json={"access_token": "abc", "expires_in": 3600})
    users = respx_mock.get(f"{API}/users").respond(json={"content": [
        {"user_id": "u-outro", "cpf": "11122233344", "status": "ACTIVE"},
        {"user_id": "u-1", "cpf": "52998224725", "status": "ACTIVE"}]})
    session = UnnoClient(CONFIG).login("cid", "s3cr3t-xyz", "529.982.247-25")
    assert cache.get(session_key(session)) == {"token": "abc", "user_uuid": "u-1"}
    assert users.calls[0].request.url.params["cpf"] == "52998224725"
    assert "s3cr3t-xyz" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))


def test_login_errors(respx_mock):
    respx_mock.post(f"{API}/auth/token").respond(401, json={"error": "invalid_client"})
    with pytest.raises(PartnerError) as exc:
        UnnoClient(CONFIG).login("cid", "x", "52998224725")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR

    respx_mock.post(f"{API}/auth/token").respond(json={"access_token": "abc", "expires_in": 3600})
    respx_mock.get(f"{API}/users").respond(json={"content": [
        {"user_id": "u-1", "cpf": "52998224725", "status": "INACTIVE"}]})
    with pytest.raises(PartnerError) as exc:
        UnnoClient(CONFIG).login("cid", "x", "52998224725")
    assert "Operador" in exc.value.message


def test_expired_token_ends_session(respx_mock):
    respx_mock.post(f"{API}/fgts/applications").respond(401, json=error("UNAUTHENTICATED"))
    with pytest.raises(PartnerError) as exc:
        UnnoFgtsAdapter(UnnoClient(CONFIG)).start_balance_query(CPFS["success"], None)
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and cache.get(session_key("env")) is None


# --- CLT -----------------------------------------------------------------------

def clt_offer(offer_id, n, net, parcela):
    return {"offer_id": offer_id, "source": "CELCOIN", "table_name": "CLT", "status": "AVAILABLE",
            "net_amount": net, "total_amount": parcela * n, "installment_amount": parcela, "installment_count": n,
            "monthly_interest_rate": 3.5, "first_due_date": "2026-11-10", "iof": 30, "cet_monthly": 3.9,
            "expires_at": "2099-01-01T00:00:00Z"}


CLT_APP = {
    "application_id": APP_ID, "status": "OFFERS_AVAILABLE", "quotes_pending": 0,
    "employments": [
        {"employment_id": "emp_ruim", "available_margin": 900, "eligibility": "INELIGIBLE"},
        {"employment_id": "emp_1", "available_margin": 480, "eligibility": "ELIGIBLE"}],
    "offers": [clt_offer("of_24", 24, 6000, 420), clt_offer("of_12", 12, 4000, 410), clt_offer("of_12b", 12, 3900, 400)],
}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(clt_adapter, "POLL_INTERVAL", 0)


class UnnoCltHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        create = self.mock.post(f"{API}/clt/applications")
        if outcome == "unavailable":
            create.respond(503, json=error("UPSTREAM_ERROR"))
            return
        create.respond(202, json={"application_id": APP_ID, "status": "AWAITING_AUTHORIZATION", "authorization": {
            "status": "NOT_AUTHORIZED", "consent_url": "https://app.unnotech.com.br/termo/x"}})
        app = {"application_id": APP_ID, "status": "NO_MARGIN", "employments": []} if outcome == "fail" else CLT_APP
        self.mock.get(f"{API}/clt/applications/{APP_ID}").respond(json=app)
        self.arrange_catalog()

    def arrange_catalog(self):
        self.mock.post(f"{API}/clt/applications/{APP_ID}/simulations").respond(202, json=CLT_APP)
        self.mock.get(f"{API}/clt/applications/{APP_ID}/status").respond(
            json={"application_id": APP_ID, "status": "OFFERS_AVAILABLE", "quotes_pending": 0, "offers_count": 3})

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("Unno não tem webhook")


class TestUnnoCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return UnnoCltAdapter(UnnoClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return UnnoCltHarness(respx_mock)


def test_clt_flow_sends_operator_and_reuses_menu(respx_mock):
    UnnoCltHarness(respx_mock).arrange("success")
    adapter = UnnoCltAdapter(UnnoClient(CONFIG))
    started = adapter.start_consult(consult_request(CPFS["success"], None))
    sent = json.loads(respx_mock.calls[-1].request.content)
    assert sent["user_uuid"] == "op-1" and sent["customer"]["gender"] == "MALE"
    assert sent["customer"]["phone"] == "11987654321" and sent["customer"]["birth_date"] == "1990-01-31"
    assert started.action_url == "https://app.unnotech.com.br/termo/x"
    assert adapter.get_consult_result(APP_ID).available_margin == 480  # o vínculo inelegível é ignorado

    result = adapter.simulate(CltSimulationRequest(APP_ID, None, "unno", 12, Decimal("4000"), None))
    sim = respx_mock.post(f"{API}/clt/applications/{APP_ID}/simulations")
    assert json.loads(sim.calls[0].request.content) == {"employment_id": "emp_1", "basis": "NET_AMOUNT",
                                                        "net_amount": 4000.0}
    assert result.external_id == "of_12" and result.installment_value == 410 and result.disbursed_amount == 4000

    # Outro prazo com o mesmo valor: mesmo menu, sem recotar.
    assert adapter.simulate(CltSimulationRequest(APP_ID, None, "unno", 24, Decimal("4000"), None)).installments == 24
    assert sim.call_count == 1
    with pytest.raises(PartnerError) as exc:
        adapter.simulate(CltSimulationRequest(APP_ID, None, "unno", 36, Decimal("4000"), None))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED and "12, 24" in exc.value.message


def test_clt_consult_pending_shows_consent_and_fail_codes(respx_mock):
    route = respx_mock.get(f"{API}/clt/applications/{APP_ID}")
    route.respond(json={"application_id": APP_ID, "status": "AWAITING_AUTHORIZATION",
                        "authorization": {"status": "NOT_AUTHORIZED", "consent_url": "https://termo/x"}})
    adapter = UnnoCltAdapter(UnnoClient(CONFIG))
    pending = adapter.get_consult_result(APP_ID)
    assert pending.status == BalanceStatus.PENDING and pending.action_url == "https://termo/x"

    route.respond(json={"application_id": APP_ID, "status": "AUTHORIZATION_UNAVAILABLE"})
    assert adapter.get_consult_result(APP_ID).error_code == ErrorCode.CLIENT_NOT_AUTHORIZED


def test_clt_business_error_keeps_unno_message(respx_mock):
    UnnoCltHarness(respx_mock).arrange("success")
    respx_mock.post(f"{API}/clt/applications/{APP_ID}/simulations").respond(
        422, json=error("INSTALLMENT_EXCEEDS_MARGIN", "A parcela pedida excede a margem disponível."))
    with pytest.raises(PartnerError) as exc:
        UnnoCltAdapter(UnnoClient(CONFIG)).simulate(CltSimulationRequest(APP_ID, None, "unno", 12, None,
                                                                         Decimal("999")))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED
    assert exc.value.message == "A parcela pedida excede a margem disponível."


def test_clt_api_polls_on_read(api, settings, respx_mock, monkeypatch):
    settings.ENABLED_PARTNERS = ["unno"]
    monkeypatch.setenv("UNNO_API_BASE_URL", CONFIG.api_base_url)
    UnnoCltHarness(respx_mock).arrange("success")
    respx_mock.get(f"{API}/clt/applications/{APP_ID}").mock(side_effect=[
        httpx.Response(200, json={"application_id": APP_ID, "status": "MARGIN_QUERY"}), httpx.Response(503),
        httpx.Response(200, json=CLT_APP)])
    body = {"partner": "unno", "cpf": CPFS["success"], "name": "Fulano", "gender": "male",
            "birth_date": "1990-01-31", "email": "f@example.com", "phone": "11987654321", "consent_accepted": True,
            "device": {"os": "Linux", "model": "Chrome", "name": "navegador", "type": "desktop"}}
    cid = api.post("/api/clt/consults/", body, content_type="application/json").json()["id"]

    assert api.get(f"/api/clt/consults/{cid}/").json()["status"] == "pending"
    assert api.get(f"/api/clt/consults/{cid}/").json()["status"] == "pending"  # 503: tenta de novo depois
    done = api.get(f"/api/clt/consults/{cid}/").json()
    assert done["status"] == "success" and Decimal(done["available_margin"]) == 480


def test_env_login_uses_unno_keys_and_reports_bank(respx_mock, settings, monkeypatch):
    """Com as chaves da Auto no .env, o backend entra sozinho uma vez e devolve o banco aprovado."""
    from integrations.base import registry

    settings.ENABLED_PARTNERS = ["unno"]
    cache.clear()
    for name, value in {"UNNO_API_BASE_URL": CONFIG.api_base_url, "UNNO_CLIENT_ID": "cid", "UNNO_CLIENT_SECRET": "sec",
                        "UNNO_OPERATOR_CPF": "529.982.247-25"}.items():
        monkeypatch.setenv(name, value)
    token = respx_mock.post(f"{API}/auth/token").respond(json={"access_token": "abc", "expires_in": 3600})
    respx_mock.get(f"{API}/users").respond(json={"content": [
        {"user_id": "u-1", "cpf": "52998224725", "status": "ACTIVE"}]})
    UnnoCltHarness(respx_mock).arrange("success")
    adapter = registry.get_adapter("clt", "unno")
    assert adapter.simulate(CltSimulationRequest(APP_ID, None, "unno", 12, Decimal("4000"), None)).bank == "CELCOIN"
    adapter.simulate(CltSimulationRequest(APP_ID, None, "unno", 24, Decimal("4000"), None))
    assert token.call_count == 1
    assert respx_mock.calls[-1].request.headers["Authorization"] == "Bearer abc"
