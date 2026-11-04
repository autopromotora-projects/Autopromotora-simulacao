import json
from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache

from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract, consult_request
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import CltSimulationRequest
from integrations.hubcredito.client import HubCreditoClient, HubCreditoConfig, session_key
from integrations.hubcredito.clt_adapter import HubCreditoCltAdapter
from integrations.hubcredito.fake import MARGIN, FakeHubCreditoClient, clt_offers

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = HubCreditoConfig(api_base_url="https://hub.test/api")
API = CONFIG.api_base_url
CPFS = {"success": make_cpf("529982247"), "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}


def envelope(value=None, errors=(), status="OK"):
    return json.loads(json.dumps({"value": value, "hasSuccess": not errors, "hasError": bool(errors),
                                  "errors": list(errors), "httpStatusCode": status}, default=str))


@pytest.fixture(autouse=True)
def session():
    cache.set(session_key("op:1"), {"token": "tok-1", "loja_id": 2701, "lojista_id": 8382}, 3600)
    set_partner_session("op:1")


def test_login_stores_token_and_first_store(respx_mock):
    set_partner_session("")
    respx_mock.post(f"{API}/Login").respond(json=envelope({
        "token": {"accessToken": "abc", "created": "2025-08-08 13:45:58", "expiration": "2025-08-08 14:45:58"},
        "lojistaId": 123, "lojasAtivas": [{"lojaId": 456, "bancarizadores": ["BMP", "J17"]}]}))
    session = HubCreditoClient(CONFIG).login("user", "s3nh4-xyz")
    assert cache.get(session_key(session)) == {"token": "abc", "loja_id": 456, "lojista_id": 123}
    assert "s3nh4-xyz" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))


def test_wrong_password_and_expired_token(respx_mock):
    respx_mock.post(f"{API}/Login").respond(400, json=envelope(errors=["Usuário ou senha inválidos"]))
    with pytest.raises(PartnerError) as exc:
        HubCreditoClient(CONFIG).login("user", "x")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR

    respx_mock.get(f"{API}/presimulacao/1").respond(401)
    with pytest.raises(PartnerError) as exc:
        HubCreditoClient(CONFIG).request("op", "GET", "/presimulacao/1")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and cache.get(session_key("op:1")) is None


# --- CLT -----------------------------------------------------------------------

PRESIM_ID = 777
PRESIM = {"id": PRESIM_ID, "idStatus": 6, "requerVinculo": True, "vinculos": [
    {"vinculoId": "cot-1", "matricula": "MAT456", "elegivel": True, "tipoInscricao": 1,
     "numeroInscricao": "12.345.678/0001-90"}]}


class HubCltHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        if outcome == "unavailable":
            self.mock.post(f"{API}/presimulacao").respond(503)
            return
        self.mock.post(f"{API}/presimulacao").respond(json=envelope({"id": PRESIM_ID, "idStatus": 0}))
        self.mock.get(f"{API}/presimulacao/{PRESIM_ID}").respond(
            json=envelope({**PRESIM, "idStatus": 9 if outcome == "fail" else 6}))
        self.arrange_catalog()

    def arrange_catalog(self):
        self.mock.post(f"{API}/Clt/simular").mock(side_effect=lambda req: httpx.Response(200, json=envelope(
            clt_offers(json.loads(req.content)["numeroParcelas"], Decimal(str(json.loads(req.content)["valor"]))))))

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("Hub não tem webhook no CLT")


class TestHubCreditoCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return HubCreditoCltAdapter(HubCreditoClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return HubCltHarness(respx_mock)


class FakeCltHarness(HubCltHarness):
    def __init__(self):
        pass

    def arrange(self, outcome):
        pass

    def arrange_catalog(self):
        pass


class TestHubCreditoFakeCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return HubCreditoCltAdapter(FakeHubCreditoClient(CONFIG))

    @pytest.fixture
    def harness(self):
        return FakeCltHarness()


def test_clt_simulation_sends_link_and_picks_installments(respx_mock):
    HubCltHarness(respx_mock).arrange("success")
    adapter = HubCreditoCltAdapter(HubCreditoClient(CONFIG))
    started = adapter.start_consult(consult_request(CPFS["success"], None))
    sent = json.loads(respx_mock.calls[-1].request.content)
    assert sent["lojaId"] == 2701 and sent["sexo"] == "Masculino" and sent["telefone"] == "11987654321"
    assert adapter.get_consult_result(started.external_id).limits.installments_max == 24

    result = adapter.simulate(CltSimulationRequest(started.external_id, None, "hubcredito", 10, Decimal("3000"), None))
    sent = json.loads(respx_mock.calls[-1].request.content)
    assert sent["idCotacao"] == "cot-1" and sent["numeroInscricaoEmpregador"] == "12345678000190"
    assert sent["PreSimulacaoId"] == PRESIM_ID and sent["valor"] == 3000
    assert result.installments == 10 and result.monthly_rate == Decimal("4.78")
    with pytest.raises(PartnerError) as exc:  # parcela acima da oferta
        adapter.simulate(CltSimulationRequest(started.external_id, None, "hubcredito", 10, None, Decimal("99999")))
    assert exc.value.code == ErrorCode.CREDIT_REJECTED


def test_clt_api_polls_on_read_and_shows_term_link(api, settings, respx_mock, monkeypatch):
    settings.ENABLED_PARTNERS = ["hubcredito"]
    monkeypatch.setenv("HUBCREDITO_API_BASE_URL", API)
    harness = HubCltHarness(respx_mock)
    harness.arrange("success")
    term = {**PRESIM, "idStatus": 11, "linkAssinaturaExterno": "https://termo.hubcredito.com.br/x"}
    respx_mock.get(f"{API}/presimulacao/{PRESIM_ID}").mock(side_effect=[
        httpx.Response(200, json=envelope(term)), httpx.Response(503), httpx.Response(200, json=envelope(PRESIM))])
    body = {"partner": "hubcredito", "cpf": CPFS["success"], "name": "Fulano", "gender": "male",
            "birth_date": "1990-01-31", "email": "f@example.com", "phone": "11987654321", "consent_accepted": True,
            "device": {"os": "Linux", "model": "Chrome", "name": "navegador", "type": "desktop"}}
    cid = api.post("/api/clt/consults/", body, content_type="application/json").json()["id"]

    first = api.get(f"/api/clt/consults/{cid}/").json()
    assert first["status"] == "pending" and first["action_url"] == "https://termo.hubcredito.com.br/x"
    assert api.get(f"/api/clt/consults/{cid}/").json()["status"] == "pending"  # 503: tenta de novo depois
    done = api.get(f"/api/clt/consults/{cid}/").json()
    assert done["status"] == "success" and Decimal(done["available_margin"]) == MARGIN
