import json
from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache

from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import BalanceStatus, CltSimulationRequest
from integrations.prata.client import PrataClient, PrataConfig, session_key
from integrations.prata.clt_adapter import PrataCltAdapter

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = PrataConfig(api_base_url="https://prata.test/v1")
API = CONFIG.api_base_url
CPFS = {"success": make_cpf("529982247"), "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}
BALANCE = f"{API}/private-payroll/celcoin/balance"
SIMULATION = f"{API}/private-payroll/celcoin/simulation"
RATES = f"{API}/products/13/rates"


def rate(id, periods, insurance=0):
    return {"id": id, "max_periods": periods, "monthly_rate": "4.98000", "insurance_premium": insurance,
            "active": 1, "min_amount": "850.00", "max_amount": "5900.00", "supplier_id": 18}


def balance(**extra):
    return {"data": {"status": "success", "eligible": True, "available_margin_amount": 199.09,
                     "base_margin_amount": 2878.31, "status_reason": None, **extra}}


def simulation(request: httpx.Request) -> httpx.Response:
    """Price a 4,98% a.m. com 1ª parcela em ~3 meses (como a Prata), sobre o valor liberado."""
    body = json.loads(request.content)
    n = {177: 28, 68: 24, 129: 12}[body["rate_id"]]
    amount = Decimal(str(body["amount"]))
    i = Decimal("0.0498")
    value = (amount * Decimal("1.03") * (1 + i) ** 2 * i / (1 - (1 + i) ** -n)).quantize(Decimal("0.01"))
    if value < 80:
        return httpx.Response(400, json={"error": {"message": f"O valor da parcela simulada R$ {value} é menor que "
                                                              "o valor mínimo possível da parcela R$ 80,00"}})
    return httpx.Response(200, json={"data": {
        "id": "sim-1", "periods": [{"amount": float(value), "installment_number": k + 1} for k in range(n)],
        "disbursed_issue_amount": float(amount), "issue_amount": float(amount * Decimal("1.03")),
        "periods_total_amount": float(value * n), "iof_amount": 55.69, "cet": 0.052, "monthly_rate": 0.0498}})


@pytest.fixture(autouse=True)
def session():
    cache.clear()
    cache.set(session_key("op:1"), "tok-1", 3600)
    set_partner_session("op:1")


class PrataHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        me = self.mock.get(f"{API}/users/me")
        if outcome == "unavailable":
            me.respond(503, json={"error": {"message": "Service Unavailable"}})
            return
        me.respond(json={"data": {"id": 1}})
        self.mock.get(BALANCE).respond(json=balance(eligible=False, status_reason="Trabalhador inexistente")
                                       if outcome == "fail" else balance())
        self.arrange_catalog()

    def arrange_catalog(self):
        self.mock.get(RATES).respond(json={"data": [rate(177, 28), rate(68, 24), rate(129, 12, insurance=1)]})
        self.mock.post(SIMULATION).mock(side_effect=simulation)

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("usamos polling na Prata")


class TestPrataCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return PrataCltAdapter(PrataClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return PrataHarness(respx_mock)


def test_consult_statuses_and_poll_throttle(respx_mock):
    adapter = PrataCltAdapter(PrataClient(CONFIG))
    cpf = CPFS["success"]
    route = respx_mock.get(BALANCE)
    route.respond(json={"data": {"status": "pending"}})
    assert adapter.get_consult_result(cpf).status == BalanceStatus.PENDING
    route.respond(json=balance())
    assert adapter.get_consult_result(cpf).status == BalanceStatus.PENDING and route.call_count == 1  # throttle
    cache.clear()
    cache.set(session_key("op:1"), "tok-1", 3600)
    ok = adapter.get_consult_result(cpf)
    assert ok.status == BalanceStatus.SUCCESS and ok.available_margin == Decimal("199.09")
    assert route.calls[-1].request.headers["Authorization"] == "Bearer tok-1"
    assert cpf not in str(list(IntegrationLog.objects.values_list("url", "request_body")))


@pytest.mark.parametrize("status,body,code", [
    (404, {"error": {"message": "Termo de autorização: Infelizmente não foi possível encontrar este registro."}},
     ErrorCode.CLIENT_NOT_AUTHORIZED),
    (400, {"error": {"message": "Este cliente já tem uma proposta aberta no CLT",
                     "errors": {"code": "proposal_already_opened", "proposal_id": 1}}}, ErrorCode.UNKNOWN),
])
def test_consult_errors(respx_mock, status, body, code):
    respx_mock.get(BALANCE).respond(status, json=body)
    result = PrataCltAdapter(PrataClient(CONFIG)).get_consult_result(CPFS["success"])
    assert result.status == BalanceStatus.FAIL and result.error_code == code


def test_no_margin_is_insufficient_balance(respx_mock):
    respx_mock.get(BALANCE).respond(json=balance(available_margin_amount=0))
    result = PrataCltAdapter(PrataClient(CONFIG)).get_consult_result(CPFS["success"])
    assert result.error_code == ErrorCode.INSUFFICIENT_BALANCE


def test_simulation_picks_table_by_term(respx_mock):
    PrataHarness(respx_mock).arrange_catalog()
    adapter = PrataCltAdapter(PrataClient(CONFIG))

    def simulate(n, amount=None, installment=None):
        return adapter.simulate(CltSimulationRequest(CPFS["success"], None, "prata", n, amount, installment))

    result = simulate(28, amount=Decimal("2000"))
    sent = json.loads(respx_mock.calls[-1].request.content)
    assert sent == {"document": CPFS["success"], "type": "net_amount", "rate_id": 177, "amount": 2000.0}
    assert result.installments == 28 and result.disbursed_amount == Decimal("2000.0")
    assert result.monthly_rate == Decimal("4.98") and result.cet == Decimal("5.2") and result.bank == "Banco Prata"
    assert simulate(12, amount=Decimal("1000")).bank == "Banco Prata (com seguro)"  # só há tabela com seguro

    by_installment = simulate(24, installment=Decimal("150"))
    assert json.loads(respx_mock.calls[-1].request.content)["rate_id"] == 68
    assert abs(by_installment.installment_value - Decimal("150")) <= Decimal("0.05")

    with pytest.raises(PartnerError) as exc:
        simulate(36, amount=Decimal("1000"))
    assert "Prazos: 12, 24, 28" in exc.value.message
    with pytest.raises(PartnerError) as exc:
        simulate(28, amount=Decimal("100"))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED and "R$ 80,00" in exc.value.message


def test_login_and_expired_token(respx_mock):
    set_partner_session("")
    login = respx_mock.post(f"{API}/users/login")
    login.respond(401, json={"error": {"message": "Credenciais inválidas"}})
    with pytest.raises(PartnerError) as exc:
        PrataClient(CONFIG).login("op@x.com", "errada")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "inválidos" in exc.value.message

    login.respond(403, text="<html>Attention Required! | Cloudflare</html>")
    with pytest.raises(PartnerError) as exc:
        PrataClient(CONFIG).login("op@x.com", "s3nh4-xyz")
    assert "bloqueou" in exc.value.message

    login.respond(403, json={"error": {"message": "Sua conta <strong>ainda não passou</strong> de Antifraude."}})
    with pytest.raises(PartnerError) as exc:
        PrataClient(CONFIG).login("op@x.com", "s3nh4-xyz")
    assert exc.value.message == "Sua conta ainda não passou de Antifraude."

    login.respond(json={"data": {"token": "tok-novo", "menu": []}})
    session = PrataClient(CONFIG).login("op@x.com", "s3nh4-xyz")
    assert cache.get(session_key(session)) == "tok-novo"
    assert "s3nh4-xyz" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))

    set_partner_session(session)
    respx_mock.get(BALANCE).respond(401, json={"error": {"message": "Unauthenticated."}})
    with pytest.raises(PartnerError) as exc:
        PrataCltAdapter(PrataClient(CONFIG)).get_consult_result(CPFS["success"])
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and cache.get(session_key(session)) is None


def test_validation_errors_are_joined():
    from integrations.prata.client import error_from_response

    err = error_from_response(422, {"error": {"message": "mal formatada", "errors": {
        "document": ["O campo CPF é obrigatório."], "amount": ["O campo Valor Liberado é obrigatório."]}}})
    assert err.code == ErrorCode.INVALID_REQUEST
    assert err.message == "O campo CPF é obrigatório. O campo Valor Liberado é obrigatório."


def test_retries_once_on_proxy_error(respx_mock):
    import httpx
    route = respx_mock.get(f"{API}/users/me")
    route.side_effect = [httpx.ProxyError("500 Internal Server Error"), httpx.Response(200, json={"data": {"id": 1}})]
    assert PrataClient(CONFIG)._send("clt.me", "GET", "/users/me") == {"data": {"id": 1}}
    assert route.call_count == 2
