import json
from decimal import Decimal

import pytest

from django.core.cache import cache

from core.correlation import set_partner_session
from core.models import IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract, consult_request
from integrations.base.errors import ErrorCode
from integrations.base.types import CltSimulationRequest
from integrations.presenca.client import PresencaClient, PresencaConfig, error_from_response, session_key
from integrations.presenca.clt_adapter import PresencaCltAdapter
from integrations.presenca.fake import FakePresencaClient, offers

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CONFIG = PresencaConfig(api_base_url="https://presenca.test")
API = CONFIG.api_base_url
CPF = make_cpf("529982247")
CPFS = {"success": CPF, "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}
AUTH_ID = "7e8caced-8495-4410-6266-8817d741d38b"
MARGIN = {"valorMargemDisponivel": 1578.24, "valorMargemBase": 1924.42, "registroEmpregaticio": "431",
          "cnpjEmpregador": "00000000", "dataAdmissao": "2013-05-17", "dataNascimento": "1997-03-30",
          "nomeMae": "NOME MAE", "sexo": "M"}


@pytest.fixture(autouse=True)
def session():
    """Sessão como a criada pelo login na página (o middleware lê o header X-Partner-Session)."""
    cache.set(session_key("sess-1"), "jwt-1", 3600)
    set_partner_session("sess-1")
    yield "sess-1"
    set_partner_session("")


class PresencaHarness:
    provider = None

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        if outcome == "unavailable":
            self.mock.post(f"{API}/consultas/termo-inss").respond(503, text="Service Unavailable")
            return
        self.mock.post(f"{API}/consultas/termo-inss").respond(json={"autorizacaoId": AUTH_ID, "shortUrl": "x"})
        self.mock.put(f"{API}/consultas/termo-inss/{AUTH_ID}").respond(json={})
        links = self.mock.post(f"{API}/v3/operacoes/consignado-privado/consultar-vinculos")
        if outcome == "fail":
            links.respond(400, json={"message": "Nenhum vínculo", "code": "VINCULO_NAO_ENCONTRADO",
                                     "emProcessamento": False})
            return
        links.respond(json={"id": [{"matricula": "431", "numeroInscricaoEmpregador": "00000000", "elegivel": True}]})
        self.mock.post(f"{API}/v3/operacoes/consignado-privado/consultar-margem").respond(json=MARGIN)

    def arrange_catalog(self):
        self.mock.post(f"{API}/v6/operacoes/simulacao/disponiveis").respond(
            json=json.loads(json.dumps(offers(Decimal("1578.24")), default=float)))

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("Presença é síncrona")


class TestPresencaCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return PresencaCltAdapter(PresencaClient(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return PresencaHarness(respx_mock)


class FakeHarness:
    provider = None

    def cpf(self, outcome):
        return CPFS[outcome]

    def arrange(self, outcome):
        pass

    def arrange_catalog(self):
        pass

    def webhook(self, outcome, external_id, cpf):
        raise AssertionError("Presença é síncrona")


class TestPresencaFakeCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return PresencaCltAdapter(FakePresencaClient(CONFIG))

    @pytest.fixture
    def harness(self):
        return FakeHarness()


def test_flow_sends_margin_data_to_simulation_and_masks_secrets(respx_mock):
    harness = PresencaHarness(respx_mock)
    harness.arrange("success")
    harness.arrange_catalog()
    adapter = PresencaCltAdapter(PresencaClient(CONFIG))
    consult = adapter.start_consult(consult_request(CPF, None))
    assert consult.external_id == AUTH_ID and consult.available_margin == Decimal("1578.24")

    result = adapter.simulate(CltSimulationRequest(AUTH_ID, None, "presenca", 18, Decimal("1000"), None))
    body = json.loads(respx_mock.calls[-1].request.content)
    assert body["tomador"]["nomeMae"] == "NOME MAE" and body["tomador"]["dataNascimento"] == "1997-03-30"
    assert body["tomador"]["vinculoEmpregaticio"] == {"cnpjEmpregador": "00000000", "registroEmpregaticio": "431"}
    assert body["proposta"] == {"valorSolicitado": 0, "quantidadeParcelas": 0, "produtoId": 28, "valorParcela": 1578.24}
    assert set(body["tomador"]["endereco"].values()) == {""}
    assert result.disbursed_amount == Decimal("1000") and result.external_id == "9918"
    assert Decimal("0") < result.installment_value < Decimal("1578.24")

    logs = str(list(IntegrationLog.objects.values_list("request_body", "response_body")))
    assert CPF not in logs and "jwt-1" not in logs
    sign = next(c.request for c in respx_mock.calls if c.request.method == "PUT")
    assert sign.headers["tenant-id"] == "superuser"


def test_simulation_without_consult_in_cache_asks_to_redo():
    with pytest.raises(Exception) as exc:
        PresencaCltAdapter(FakePresencaClient(CONFIG)).simulate(
            CltSimulationRequest("desconhecido", None, "presenca", 12, None, Decimal("100")))
    assert exc.value.code == ErrorCode.INVALID_REQUEST


@pytest.mark.parametrize("status,body,expected", [
    (400, {"errors": ["x"], "errorCodes": ["PRAZO_NAO_PERMITIDO"]}, ErrorCode.CREDIT_REJECTED),
    (400, {"message": "x", "code": "CONSULTA_EM_PROCESSAMENTO"}, ErrorCode.PARTNER_UNAVAILABLE),
    (400, {"result": "x", "code": "TERMO_INVALIDO_OU_AUSENTE"}, ErrorCode.CLIENT_NOT_AUTHORIZED),
    (400, {"message": "x", "code": "NAO_CATEGORIZADO"}, ErrorCode.UNKNOWN),
    (400, {"errors": ["sem código"]}, ErrorCode.INVALID_REQUEST),
    (429, None, ErrorCode.PARTNER_UNAVAILABLE),
    (401, None, ErrorCode.PARTNER_AUTH_ERROR),
])
def test_error_codes(status, body, expected):
    assert error_from_response(status, body).code == expected


def test_login_stores_only_token_and_masks_password(respx_mock):
    respx_mock.post(f"{API}/login").respond(json={"token": "jwt-2", "expireAt": "2099-01-01T00:00:00Z"})
    session = PresencaClient(CONFIG).login("usuario", "s3nh4")
    assert cache.get(session_key(session)) == "jwt-2"
    assert "s3nh4" not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))


def test_invalid_login(respx_mock):
    respx_mock.post(f"{API}/login").respond(400, json={"errors": ["Usuário ou senha inválidos"]})
    with pytest.raises(Exception) as exc:
        PresencaClient(CONFIG).login("usuario", "x")
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR and "inválidos" in exc.value.message


def test_expired_session_asks_login_again(respx_mock):
    set_partner_session("outra")
    with pytest.raises(Exception) as exc:
        PresencaCltAdapter(PresencaClient(CONFIG)).start_consult(consult_request(CPF, None))
    assert exc.value.code == ErrorCode.PARTNER_AUTH_ERROR


def test_api_flow_with_fake(api, settings, monkeypatch):
    settings.ENABLED_PARTNERS = ["v8", "presenca"]
    monkeypatch.setenv("PRESENCA_USE_FAKE", "true")
    [presenca] = [p for p in api.get("/api/partners/?product=clt").json() if p["slug"] == "presenca"]
    assert presenca["requires_login"] is True
    bad = api.post("/api/partners/presenca/login/", {"login": "u", "senha": "errada"}, content_type="application/json")
    assert bad.status_code == 502 and bad.json()["error"]["code"] == "PARTNER_AUTH_ERROR"
    login = api.post("/api/partners/presenca/login/", {"login": "u", "senha": "x"}, content_type="application/json")
    api.defaults["HTTP_X_PARTNER_SESSION"] = login.json()["session"]
    consult = api.post("/api/clt/consults/", {
        "partner": "presenca", "cpf": CPF, "name": "Fulano de Tal", "gender": "female", "birth_date": "1990-01-31",
        "email": "f@example.com", "phone": "(11) 98765-4321", "consent_accepted": True,
        "device": {"os": "Linux", "model": "Chrome", "name": "navegador", "type": "desktop"},
    }, content_type="application/json").json()
    consult = api.get(f"/api/clt/consults/{consult['id']}/").json()
    assert consult["status"] == "success" and consult["available_margin"] == "1578.24"
    [table] = api.get("/api/clt/fee-tables/?partner=presenca").json()
    response = api.post("/api/clt/simulations/", {"consult_id": consult["id"], "fee_table_id": table["id"],
                                                   "installments": 12, "installment_value": "300.00"},
                        content_type="application/json")
    assert response.status_code == 201, response.json()
    assert response.json()["installment_value"] == "300.00"

    assert api.post("/api/partners/presenca/logout/").status_code == 200
    again = api.get("/api/clt/fee-tables/?partner=presenca")
    assert again.status_code == 200  # tabela única não depende de sessão
    after = api.post("/api/clt/simulations/", {"consult_id": consult["id"], "fee_table_id": table["id"],
                                                "installments": 12, "installment_value": "300.00"},
                     content_type="application/json")
    assert after.json()["error"]["code"] == "PARTNER_AUTH_ERROR"
