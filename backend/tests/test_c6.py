import json
from decimal import Decimal

import pytest
from django.core.cache import cache

from clt.models import Proposal
from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract, consult_request
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import CltSimulationRequest
from integrations.c6.client import C6Client, C6Config, session_key
from integrations.c6.clt_adapter import C6CltAdapter

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = C6Config(api_base_url="https://c6.test")
API = CONFIG.api_base_url
CPFS = {"success": make_cpf("529982247"), "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}
STATUS = f"{API}/marketplace/authorization/status"
LINK = f"{API}/marketplace/authorization/generate-liveness"
OFFER = f"{API}/marketplace/worker-payroll-loan-offers"
SIMULATION = f"{OFFER}/simulation"
INCLUDE = f"{OFFER}/include"


def condition(sim_id, valor_cliente, parcela=93.48):  # formato de "condicao" do manual (simulação V2)
    return {"condicao": {
        "id_simulacao": sim_id, "convenio": {"codigo": "800016", "descricao": "Trabalhador Seguro"},
        "quantidade_parcelas": 48, "valor_principal": 2820.04, "valor_parcela": parcela, "valor_bruto": 4487.04,
        "valor_iof": 85.42, "valor_cliente": valor_cliente, "data_primeiro_vencimento": "2026-02-01",
        "custo_total_efetivo_mensal": 2.32, "taxa_cliente_mensal": 1.88,
    }}


SIM_RESPONSE = {"condicoes_credito": [
    {"condicao": {"id_simulacao": "invalida", "convenio": {"observacao": "Convênio inválido."}, "valor_parcela": 0.0,
                  "valor_cliente": 0.0, "data_primeiro_vencimento": "0001-01-01"}},
    condition("seguro-4", 2431.47), condition("seguro-2", 2559.78),
]}


@pytest.fixture(autouse=True)
def session():
    cache.set(session_key("op:1"), {"token": "tok-1", "typist_code": "DIG01", "certificate_cpf": "11122233344"}, 3600)
    set_partner_session("op:1")


class C6Harness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        if outcome == "unavailable":
            self.mock.post(STATUS).respond(503)
            return
        status = {"fail": "NAO_AUTORIZADO", "success": "AUTORIZADO"}[outcome]
        self.mock.post(STATUS).respond(json={"status": status, "observacao": ""})
        self.mock.post(LINK).respond(json={"link": "http://web.c6consig.com.br/x", "data_expiracao": "2026-12-01"})
        self.mock.post(OFFER).respond(json={"trabalhador": {
            "valor_cliente": "1234.22", "quantidade_parcelas": "24", "valor_parcela": "123.42"}})

    def arrange_catalog(self):
        self.mock.post(SIMULATION).respond(json=SIM_RESPONSE)

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("C6 não tem webhook no CLT")


class TestC6CltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return C6CltAdapter(C6Client(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return C6Harness(respx_mock)


def test_login_stores_token_and_operator_codes(respx_mock):
    route = respx_mock.post(f"{API}/auth/token").respond(json={"access_token": "tok-2", "expires_in_seconds": 1199})
    session = C6Client(CONFIG).login("user", "secret", "DIG02", "55566677788")
    assert b"username=user" in route.calls[0].request.content
    assert cache.get(session_key(session)) == {"token": "tok-2", "typist_code": "DIG02",
                                               "certificate_cpf": "55566677788"}
    assert "secret" not in json.dumps(IntegrationLog.objects.get(operation="auth.login").request_body)


def test_waiting_authorization_sends_link_and_stays_pending(respx_mock):
    respx_mock.post(STATUS).respond(json={"status": "AGUARDANDO_AUTORIZACAO"})
    link = respx_mock.post(LINK).respond(json={"link": "http://web.c6consig.com.br/x"})
    adapter = C6CltAdapter(C6Client(CONFIG))
    started = adapter.start_consult(consult_request(CPFS["success"], None))
    assert started.action_url == "http://web.c6consig.com.br/x"
    assert json.loads(link.calls[0].request.content)["telefone"] == {"numero": "987654321", "codigo_area": "11"}
    assert respx_mock.calls[0].request.headers["Authorization"] == "tok-1"  # sem "Bearer"
    polled = adapter.get_consult_result(started.external_id)
    assert polled.status == "pending" and polled.action_url == "http://web.c6consig.com.br/x"


def test_simulate_picks_best_valid_condition(respx_mock):
    route = respx_mock.post(SIMULATION).respond(json=SIM_RESPONSE)
    adapter = C6CltAdapter(C6Client(CONFIG))
    result = adapter.simulate(CltSimulationRequest(CPFS["success"], None, "c6", 24, None, Decimal("300")))
    assert json.loads(route.calls[0].request.content) == {
        "cpf": CPFS["success"], "prazo": 24, "tipo_simulacao": "POR_VALOR_PARCELA", "valor_parcela": 300.0}
    assert route.calls[0].request.headers["Accept"] == "application/vnd.c6bank_simulate_proposal_v2+json"
    assert result.external_id == "seguro-2" and result.disbursed_amount == Decimal("2559.78")

    route.respond(json={"condicoes_credito": SIM_RESPONSE["condicoes_credito"][:1]})
    with pytest.raises(PartnerError) as exc:
        adapter.simulate(CltSimulationRequest(CPFS["success"], None, "c6", 24, Decimal("1000"), None))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED and "Convênio inválido" in exc.value.original


def test_proposal_api_includes_once(api, settings, respx_mock, monkeypatch):
    settings.ENABLED_PARTNERS = ["c6"]
    monkeypatch.setenv("C6_API_BASE_URL", API)
    harness = C6Harness(respx_mock)
    harness.arrange("success")
    harness.arrange_catalog()
    include = respx_mock.post(INCLUDE).respond(json={"numero_proposta": "900123456"})
    consult = {"partner": "c6", "cpf": CPFS["success"], "name": "Fulano", "gender": "male",
               "birth_date": "1990-01-31", "email": "f@example.com", "phone": "11987654321", "consent_accepted": True,
               "device": {"os": "Linux", "model": "Chrome", "name": "navegador", "type": "desktop"}}
    cid = api.post("/api/clt/consults/", consult, content_type="application/json").json()["id"]
    assert api.get(f"/api/clt/consults/{cid}/").json()["status"] == "success"
    sim = api.post("/api/clt/simulations/", {"consult_id": cid, "fee_table_id": "c6", "installments": 24,
                                             "disbursed_amount": "1000"}, content_type="application/json").json()

    body = {"simulation_id": sim["id"], "phone": "(11) 98765-4321",
            "address": {"street": "Rua das Américas", "number": "13", "zip_code": "30433-344",
                        "district": "Jardim América", "city": "São Paulo", "state": "sp"},
            "bank_account": {"account_type": "checking", "bank": "336", "branch": "0001", "account": "38946521",
                             "account_digit": "1"}}
    created = api.post("/api/clt/proposals/", body, content_type="application/json")
    assert created.status_code == 201 and created.json()["number"] == "900123456"
    sent = json.loads(include.calls[0].request.content)
    assert sent["id_simulacao"] == "seguro-2" and sent["cpf"] == CPFS["success"] and sent["uf"] == "SP"
    assert sent["cep"] == "30433344" and sent["ddd"] == "11" and sent["numero_telefone"] == "987654321"
    assert sent["codigo_origem_6"] == "DIG01" and sent["numero_cpf_certificado"] == "11122233344"
    assert sent["dados_bancarios"]["tipo_conta"] == "ContaCorrenteIndividual"

    again = api.post("/api/clt/proposals/", body, content_type="application/json")
    assert again.status_code == 409 and include.call_count == 1 and Proposal.objects.count() == 1
