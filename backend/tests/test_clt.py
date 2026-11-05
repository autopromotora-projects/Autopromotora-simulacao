import json

import pytest

from clt.models import MarginConsult
from core.models import InboundWebhook, IntegrationLog
from integrations.base.clt_contract_tests import CltAdapterContract
from integrations.base.errors import ErrorCode
from integrations.v8 import mappers
from integrations.v8.client import V8Client
from integrations.v8.clt_adapter import V8CltAdapter
from integrations.v8.fake import CLT_CONFIGS, FakeV8CltAdapter, consult_webhook_payload

from .helpers import make_cpf
from .test_v8 import API, CONFIG

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("v8_session")]
CPF = make_cpf("529982247")
SIMULATION = {  # exemplo da doc da V8 (POST /private-consignment/simulation)
    "id_simulation": "sim-uuid", "partner_id": "p", "number_of_installments": 12, "monthly_interest_rate": 3.49,
    "disbursement_amount": 1000, "installment_value": 104.17, "operation_amount": 1250.04, "issue_amount": 1032.1,
    "disbursed_issue_amount": 1000, "disbursement_option": {
        "iof_amount": 32.1, "total_pre_fixed_amount": 0, "cet": 3.9, "contract_fee_amount": 0,
        "disbursement_date": "2026-10-01", "first_due_date": "2026-11-10", "final_disbursement_amount": 1000,
        "installments": []},
}


# --- contrato ---------------------------------------------------------------------

class V8CltHarness:
    provider = "qi"

    def __init__(self, respx_mock):
        self.mock = respx_mock

    def cpf(self, outcome):
        return {"success": CPF, "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}[outcome]

    def arrange(self, outcome):
        if outcome == "unavailable":
            self.mock.post(f"{API}/private-consignment/consult").respond(503, json={"message": "Service Unavailable"})
            return
        self.mock.post(f"{API}/private-consignment/consult").respond(json={"id": "consult-1"})
        self.mock.post(f"{API}/private-consignment/consult/consult-1/authorize").respond(text="Successful response")

    def arrange_catalog(self):
        self.mock.get(f"{API}/private-consignment/simulation/configs").respond(json=CLT_CONFIGS)
        self.mock.post(f"{API}/private-consignment/simulation").respond(json=SIMULATION)

    def webhook(self, outcome, external_id, cpf):
        return "clt-consult", consult_webhook_payload(external_id, cpf)


class TestV8CltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return V8CltAdapter(V8Client(CONFIG))

    @pytest.fixture
    def harness(self, respx_mock):
        return V8CltHarness(respx_mock)


class FakeCltHarness:
    provider = "qi"

    def cpf(self, outcome):
        return {"success": CPF, "fail": make_cpf("900000001"), "unavailable": make_cpf("700000001")}[outcome]

    def arrange(self, outcome):
        pass

    def arrange_catalog(self):
        pass

    def webhook(self, outcome, external_id, cpf):
        return "clt-consult", consult_webhook_payload(external_id, cpf)


class TestV8FakeCltContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self):
        return FakeV8CltAdapter(CONFIG)

    @pytest.fixture
    def harness(self):
        return FakeCltHarness()


# --- adaptador V8 / mappers --------------------------------------------------------

def test_consult_sends_term_and_authorization(respx_mock):
    V8CltHarness(respx_mock).arrange("success")
    from integrations.base.clt_contract_tests import consult_request

    V8CltAdapter(V8Client(CONFIG)).start_consult(consult_request(CPF, "qi"))
    create, authorize = [c.request for c in respx_mock.calls if c.request.url.host == "api.test"]
    assert json.loads(create.content) == {
        "borrowerDocumentNumber": CPF, "gender": "male", "birthDate": "1990-01-31", "signerName": "Fulano de Tal",
        "signerEmail": "fulano@example.com",
        "signerPhone": {"phoneNumber": "987654321", "countryCode": "55", "areaCode": "11"}, "provider": "QI",
    }
    assert json.loads(authorize.content) == {"operationalSystem": "Linux", "deviceModel": "Chrome",
                                             "deviceName": "navegador", "deviceType": "desktop"}
    assert CPF not in str(list(IntegrationLog.objects.values_list("request_body", flat=True)))


def test_simulate_sends_only_the_informed_amount(respx_mock):
    route = respx_mock.post(f"{API}/private-consignment/simulation").respond(json=SIMULATION)
    from decimal import Decimal

    from integrations.base.types import CltSimulationRequest

    result = V8CltAdapter(V8Client(CONFIG)).simulate(CltSimulationRequest(
        "consult-1", "qi", "cfg", 12, disbursed_amount=None, installment_value=Decimal("104.17")))
    assert json.loads(route.calls[0].request.content) == {
        "consult_id": "consult-1", "config_id": "cfg", "number_of_installments": 12, "provider": "QI",
        "installment_face_value": 104.17,
    }
    assert str(result.installment_value) == "104.17" and str(result.first_due_date) == "2026-11-10"


@pytest.mark.parametrize("status,expected", [("WAITING_CONSENT", "pending"), ("WAITING_CREDIT_ANALYSIS", "pending"),
                                             ("SUCCESS", "success"), ("FAILED", "fail"), ("REJECTED", "fail")])
def test_consult_statuses(status, expected):
    result = mappers.consult_from_webhook({"consultId": "c", "status": status})
    assert result.status == expected
    if status == "REJECTED":
        assert result.error_code == ErrorCode.CREDIT_REJECTED


# --- API ---------------------------------------------------------------------------

BODY = {"partner": "v8", "provider": "qi", "cpf": "529.982.247-25", "name": "Fulano de Tal", "gender": "female",
        "birth_date": "1990-01-31", "email": "f@example.com", "phone": "(11) 98765-4321",
        "device": {"os": "Linux", "model": "Chrome", "name": "navegador", "type": "desktop"}, "consent_accepted": True}


def create(api, **body):
    return api.post("/api/clt/consults/", {**BODY, **body}, content_type="application/json")


def consult_id(api, capture, **body):
    with capture(execute=True):
        return create(api, **body).json()["id"]


def test_partners_lists_clt(api, v8_fake, connect):
    connect("v8")
    [v8] = api.get("/api/partners/?product=clt").json()
    assert v8["providers"] == [{"slug": "qi", "name": "QI Tech"}]
    assert v8["capabilities"]["balance_mode"] == "webhook"
    assert v8["capabilities"]["consult_fields"] == ["birth_date", "email", "gender", "name", "phone"]


def test_consult_webhook_flow_success(api, v8_fake, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = create(api)
    assert response.status_code == 202 and response.json()["status"] == "pending"
    detail = api.get(f"/api/clt/consults/{response.json()['id']}/").json()
    assert detail == {
        "id": response.json()["id"], "partner": "v8", "provider": "qi", "cpf_masked": "529.***.***-25",
        "status": "success", "available_margin": "350.00", "error": None, "action_url": None,
        "limits": {"installments_min": 6, "installments_max": 24, "value_min": "800", "value_max": "25000"},
    }
    assert InboundWebhook.objects.get().status == "processed"


@pytest.mark.parametrize("first9,code", [("900000001", "CREDIT_REJECTED"), ("800000001", "UNKNOWN"),
                                         ("700000001", "PARTNER_UNAVAILABLE")])
def test_consult_fail_normalized(api, v8_fake, django_capture_on_commit_callbacks, first9, code):
    cid = consult_id(api, django_capture_on_commit_callbacks, cpf=make_cpf(first9))
    detail = api.get(f"/api/clt/consults/{cid}/").json()
    assert detail["status"] == "fail" and detail["error"]["code"] == code and detail["error"]["message"]


def test_consult_dedup_pending(api, v8_fake):
    assert create(api).json() == create(api).json()
    assert MarginConsult.objects.count() == 1


def test_stale_pending_consult_does_not_block_a_new_one(api, v8_fake):
    from datetime import timedelta

    from django.utils import timezone

    first = create(api).json()["id"]
    MarginConsult.objects.filter(pk=first).update(created_at=timezone.now() - timedelta(minutes=16))
    second = create(api).json()["id"]
    assert second != first
    assert MarginConsult.objects.get(pk=first).error_code == "PARTNER_UNAVAILABLE"


@pytest.mark.parametrize("body,message", [
    ({"consent_accepted": False}, "consent_accepted: O cliente precisa aceitar o termo de autorização."),
    ({"phone": "98765"}, "phone: Informe o celular com DDD."),
    ({"cpf": "52998224724"}, "cpf: CPF inválido."),
    ({"provider": "bms"}, "Selecione uma instituição financeira válida para este parceiro."),
    ({"email": "", "birth_date": None}, "Informe a data de nascimento, o e-mail do cliente."),  # V8 pede todos
])
def test_consult_validation(api, v8_fake, body, message):
    response = create(api, **body)
    assert response.status_code == 400 and response.json()["error"]["message"] == message


def test_fee_tables(api, v8_fake):
    [first, _] = api.get("/api/clt/fee-tables/?partner=v8&provider=qi").json()
    assert first == {"id": "8dd56cfa-5c86-413b-a973-69d3d1ad3c16", "label": "clt-padrao", "monthly_rate": "3.49",
                     "annual_rate": None, "is_default": False, "installment_options": [6, 12, 18, 24]}


def simulate(api, cid, **body):
    return api.post("/api/clt/simulations/", {"consult_id": cid, "fee_table_id": "8dd56cfa-5c86-413b-a973-69d3d1ad3c16",
                                              "installments": 12, "disbursed_amount": "1000.00", **body},
                    content_type="application/json")


def test_simulation_success(api, v8_fake, django_capture_on_commit_callbacks):
    response = simulate(api, consult_id(api, django_capture_on_commit_callbacks))
    assert response.status_code == 201
    data = response.json()
    assert set(data) == {"id", "partner", "provider", "bank", "installments", "first_due_date", "installment_value",
                         "disbursed_amount", "operation_amount", "issue_amount", "iof", "cet", "monthly_rate"}
    assert data["installments"] == 12 and data["disbursed_amount"] == "1000.00" and data["monthly_rate"] == "3.490000"
    assert data["installment_value"] == "103.42"  # Price: 1000 * 0.0349 / (1 - 1.0349^-12)


@pytest.mark.parametrize("body,message", [
    ({"installments": 36}, "Informe entre 6 e 24 parcelas."),  # tabela aceita 36, margem não
    ({"installments": 7}, "Prazo não disponível para a tabela escolhida."),
    ({"fee_table_id": "x"}, "Tabela de juros inválida ou indisponível."),
    ({"installment_value": "100.00"}, "Informe o valor desejado ou o valor da parcela (apenas um)."),
])
def test_simulation_validation(api, v8_fake, django_capture_on_commit_callbacks, body, message):
    cid = consult_id(api, django_capture_on_commit_callbacks)
    if body.get("installments") == 36:
        body["fee_table_id"] = "5b0c9a2e-1f7d-4c43-9a55-0e4e2f4c7d11"
    response = simulate(api, cid, **body)
    assert response.status_code == 400 and response.json()["error"]["message"] == message


def test_simulation_requires_successful_consult(api, v8_fake):
    cid = create(api).json()["id"]  # webhook não entregue: continua pending
    response = simulate(api, cid)
    assert response.status_code == 409 and response.json()["error"]["code"] == "CONSULT_NOT_READY"


# --- webhook ---------------------------------------------------------------------

def test_consult_webhook_route(client, v8_secret, django_capture_on_commit_callbacks):
    consult = MarginConsult.objects.create(partner="v8", provider="qi", cpf=CPF, external_id="c-9")
    for status in ("WAITING_CONSULT", "SUCCESS", "REJECTED"):  # intermediário, final, atrasado
        with django_capture_on_commit_callbacks(execute=True):
            payload = consult_webhook_payload("c-9", make_cpf("900000001") if status == "REJECTED" else CPF)
            response = client.post("/webhooks/v8/clt-consult/s3cr3t/", json.dumps({**payload, "status": status}),
                                   content_type="application/json")
        assert response.status_code == 200
    consult.refresh_from_db()
    assert consult.status == "success" and str(consult.available_margin) == "350.00"


def test_webhook_before_consult_is_saved_is_retried(client, v8_secret, django_capture_on_commit_callbacks):
    from celery.exceptions import Retry

    from core.webhooks.tasks import process_webhook

    payload = json.dumps(consult_webhook_payload("c-early", CPF))
    with pytest.raises(Retry), django_capture_on_commit_callbacks(execute=True):  # agenda nova tentativa
        client.post("/webhooks/v8/clt-consult/s3cr3t/", payload, content_type="application/json")
    webhook = InboundWebhook.objects.get()
    assert webhook.status == "failed" and "ainda não gravada" in webhook.error

    consult = MarginConsult.objects.create(partner="v8", provider="qi", cpf=CPF, external_id="c-early")
    assert process_webhook(str(webhook.pk)) == "processed"
    consult.refresh_from_db()
    assert consult.status == "success"


def test_consult_start_error_keeps_partner_message(api, monkeypatch, v8_fake):
    """A mensagem pt-BR do PartnerError (ex.: validação da Lotus) chega ao operador, não a genérica."""
    from integrations.base.errors import ErrorCode, PartnerError
    from integrations.v8.fake import FakeV8CltAdapter

    def fail(self, request):
        raise PartnerError(ErrorCode.INVALID_REQUEST, original="HTTP 400", message="name precisa conter nome e sobrenome")
    monkeypatch.setattr(FakeV8CltAdapter, "start_consult", fail)
    detail = create(api).json()
    assert api.get(f"/api/clt/consults/{detail['id']}/").json()["error"] == {
        "code": "INVALID_REQUEST", "message": "name precisa conter nome e sobrenome"}
