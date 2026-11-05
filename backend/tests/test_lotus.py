import json
from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache

from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract, consult_request
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import BalanceStatus, CltSimulationRequest
from integrations.lotus.client import LotusClient, LotusConfig, session_key
from integrations.lotus.clt_adapter import LotusCltAdapter

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = LotusConfig(api_base_url="https://lotus.test/v1")
API = f"{CONFIG.api_base_url}/clt"
CPFS = {"success": make_cpf("529982247"), "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}
PID = "7dd1bdcb-42ac-4ddc-b227-a8916df41b6f"
DETAILS = f"{API}/proposals/{PID}/details"
PRESIM = f"{API}/proposals/{PID}/pre-simulation"
SHORT_LINK = "https://app.taya/credit-clt/borrower-flow/7dd1bdcb"


def details(status, max_loan=None):
    return {"id": PID, "code": 11, "status": status, "shortLink": SHORT_LINK, "signatureLink": None,
            "maxLoan": max_loan}


def pre_simulation(request: httpx.Request) -> httpx.Response:
    """Price a 2% a.m.: uma opção por prazo, parcela proporcional ao loanAmount (centavos)."""
    loan = Decimal(json.loads(request.content)["loanAmount"]) / 100
    options = []
    for n in (12, 24):
        factor = Decimal("0.02") / (1 - Decimal("1.02") ** -n)
        options.append({"id": f"opt-{n}", "installments": n, "installmentsValue": float((loan * factor).quantize(
            Decimal("0.01"))), "monthlyInterestRate": 2.0, "iof": 18.25, "tac": 0, "totalTransfer": float(loan)})
    return httpx.Response(201, json={"id": "sim-1", "installmentsData": options})


@pytest.fixture(autouse=True)
def session():
    cache.set(session_key("op:1"), "tok-1", 3600)
    set_partner_session("op:1")


class LotusHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        create = self.mock.post(f"{API}/proposal-lead")
        if outcome == "unavailable":
            create.respond(503, json={"message": "Service Unavailable", "statusCode": 503})
            return
        # Formato da API de produção (a doc mostra só {"status", "proposalId"}).
        create.respond(202, json={"results": [{"success": True, "cltFlowId": "f1", "proposal": {
            "status": "PENDING_PARTNER_INTEGRATION", "proposalId": PID}}]})
        self.mock.get(DETAILS).respond(json=details("CREDIT_ANALYSIS_REPROVED") if outcome == "fail"
                                       else details("CREDIT_ANALYSIS_APPROVED", 500000))
        self.arrange_catalog()

    def arrange_catalog(self):
        self.mock.post(PRESIM).mock(side_effect=pre_simulation)

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("usamos polling na Lotus")


class TestLotusCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return LotusCltAdapter(LotusClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return LotusHarness(respx_mock)


def test_consult_sends_lead_and_shows_consent_link(respx_mock):
    LotusHarness(respx_mock).arrange("success")
    adapter = LotusCltAdapter(LotusClient(CONFIG))
    started = adapter.start_consult(consult_request(CPFS["success"], None))
    sent = respx_mock.calls[-1].request
    assert json.loads(sent.content) == {"name": "Fulano de Tal", "cpf": CPFS["success"], "phone": "11987654321",
                                        "birthDate": "1990-01-31"}
    assert sent.headers["Authorization"] == "Bearer tok-1" and started.external_id == PID

    respx_mock.get(DETAILS).respond(json=details("WAITING_AGREEMENT_REQUEST"))
    pending = adapter.get_consult_result(PID)
    assert pending.status == BalanceStatus.PENDING and pending.action_url == SHORT_LINK
    respx_mock.get(DETAILS).respond(json=details("WAITING_CREDIT_ANALYSIS"))
    assert adapter.get_consult_result(PID).action_url is None  # já consentiu: não mostra mais o link

    respx_mock.get(DETAILS).respond(json=details("CREDIT_ANALYSIS_APPROVED", 500000))
    approved = adapter.get_consult_result(PID)
    assert approved.status == BalanceStatus.SUCCESS and approved.available_margin is None
    assert approved.limits.value_max == Decimal("5000.00")  # maxLoan vem em centavos
    assert CPFS["success"] not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))


@pytest.mark.parametrize("status,code", [("CONSENT_REJECTED", ErrorCode.CLIENT_NOT_AUTHORIZED),
                                         ("REFUSED", ErrorCode.CREDIT_REJECTED), ("EXPIRED", ErrorCode.UNKNOWN)])
def test_terminal_statuses(respx_mock, status, code):
    respx_mock.get(DETAILS).respond(json=details(status))
    result = LotusCltAdapter(LotusClient(CONFIG)).get_consult_result(PID)
    assert result.status == BalanceStatus.FAIL and result.error_code == code


def test_simulation_by_amount_by_installment_and_limits(respx_mock):
    respx_mock.get(DETAILS).respond(json=details("CREDIT_ANALYSIS_APPROVED", 500000))
    presim = respx_mock.post(PRESIM).mock(side_effect=pre_simulation)
    adapter = LotusCltAdapter(LotusClient(CONFIG))

    def simulate(n, amount=None, installment=None):
        return adapter.simulate(CltSimulationRequest(PID, None, "lotus", n, amount, installment))

    result = simulate(12, amount=Decimal("1000.00"))
    assert json.loads(presim.calls[-1].request.content) == {"loanAmount": 100000}
    assert result.external_id == "opt-12" and result.disbursed_amount == Decimal("1000.0")
    assert result.installment_value == Decimal("94.56") and result.operation_amount == Decimal("1134.72")

    by_installment = simulate(24, installment=Decimal("100"))  # escala a partir do limite (R$ 5.000)
    assert abs(by_installment.installment_value - Decimal("100")) <= Decimal("0.05")
    assert simulate(24, installment=Decimal("99999")).disbursed_amount == Decimal("5000.0")  # parcela acima: o teto

    with pytest.raises(PartnerError) as exc:
        simulate(12, amount=Decimal("6000"))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED and "R$ 5.000,00" in exc.value.message
    with pytest.raises(PartnerError) as exc:
        simulate(36, amount=Decimal("1000"))
    assert "Prazos ofertados: 12, 24" in exc.value.message


def test_login_and_expired_token(respx_mock):
    set_partner_session("")
    signin = respx_mock.post(f"{CONFIG.api_base_url}/auth/signin")
    signin.respond(401, json={"message": "Credenciais inválidas.", "error": "Unauthorized", "statusCode": 401})
    with pytest.raises(PartnerError) as exc:
        LotusClient(CONFIG).login("op@x.com", "errada")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "inválidos" in exc.value.message

    signin.respond(json={"token": "tok-novo"})
    session = LotusClient(CONFIG).login("op@x.com", "s3nh4-xyz")
    assert cache.get(session_key(session)) == "tok-novo"
    assert "s3nh4-xyz" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))

    set_partner_session(session)
    respx_mock.get(DETAILS).respond(401, json={"message": "Unauthorized", "statusCode": 401})
    with pytest.raises(PartnerError) as exc:
        LotusCltAdapter(LotusClient(CONFIG)).get_consult_result(PID)
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and cache.get(session_key(session)) is None


def test_validation_message_is_shown(respx_mock):
    respx_mock.post(f"{API}/proposal-lead").respond(400, json={
        "message": ["name precisa conter nome e sobrenome"], "error": "Bad Request", "statusCode": 400})
    with pytest.raises(PartnerError) as exc:
        LotusCltAdapter(LotusClient(CONFIG)).start_consult(consult_request(CPFS["success"], None))
    assert exc.value.code == ErrorCode.INVALID_REQUEST and exc.value.message == "name precisa conter nome e sobrenome"


@pytest.mark.parametrize("body,code", [
    ({"status": "PENDING_PARTNER_INTEGRATION", "proposalId": "p-doc"}, None),  # formato da documentação
    ({"results": [{"success": False, "message": "CPF com proposta em andamento"}]}, ErrorCode.INVALID_REQUEST),
])
def test_proposal_lead_response_shapes(respx_mock, body, code):
    respx_mock.post(f"{API}/proposal-lead").respond(202, json=body)
    adapter = LotusCltAdapter(LotusClient(CONFIG))
    if code is None:
        assert adapter.start_consult(consult_request(CPFS["success"], None)).external_id == "p-doc"
        return
    with pytest.raises(PartnerError) as exc:
        adapter.start_consult(consult_request(CPFS["success"], None))
    assert exc.value.code == code and exc.value.message == "CPF com proposta em andamento"
