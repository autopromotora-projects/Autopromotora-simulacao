from datetime import date

import pytest

from core.models import IntegrationLog
from fgts.models import BalanceQuery
from integrations.base import registry
from integrations.base.types import BalanceMode

from .adapters import CPF_FAIL, CPF_SUCCESS, MemoryAdapter, partner
from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CPF = make_cpf("529982247")


def create(api, **body):
    return api.post("/api/fgts/balance-queries/", {"partner": "v8", "provider": "bms", "cpf": CPF, **body},
                    content_type="application/json")


def installments(n):
    return [{"due_date": date(date.today().year + i + 1, 1, 1).isoformat(), "amount": "150.00"} for i in range(n)]


# --- auth / partners ----------------------------------------------------------

def test_requires_internal_api_key(client):
    response = client.get("/api/partners/?product=fgts")
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "UNAUTHORIZED", "message": "Chave de API interna ausente ou inválida."}}
    assert client.get("/api/partners/", HTTP_X_INTERNAL_API_KEY="errada").status_code == 401


def test_partners(api, v8_fake, connect):
    assert api.get("/api/partners/?product=fgts").json() == []  # sem login salvo: banco pulado
    connect("v8")
    [v8] = api.get("/api/partners/?product=fgts").json()
    assert v8["slug"] == "v8" and v8["name"] == "V8 Digital"
    assert {"slug": "bms", "name": "BMS"} in v8["providers"]
    assert v8["capabilities"] == {"balance_mode": "webhook", "requires_fee_table": True,
                                  "min_installments": 2, "max_installments": 10, "proposal": False}
    assert api.get("/api/partners/?product=nao-existe").json() == []


# --- saldo (modo webhook, via fake da V8) -----------------------------------

def test_balance_webhook_flow_success(api, v8_fake, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = create(api, cpf="529.982.247-25")
    assert response.status_code == 202 and response.json()["status"] == "pending"
    detail = api.get(f"/api/fgts/balance-queries/{response.json()['id']}/").json()
    assert detail["status"] == "success" and detail["cpf_masked"] == "529.***.***-25" and detail["error"] is None
    assert detail["partner"] == "v8" and detail["provider"] == "bms"
    assert detail["amount"] and len(detail["installments"]) == 7
    assert set(detail["installments"][0]) == {"due_date", "amount"}


@pytest.mark.parametrize("first9,code", [("900000001", "CLIENT_NOT_AUTHORIZED"), ("800000001", "INSUFFICIENT_BALANCE"),
                                         ("700000001", "PARTNER_UNAVAILABLE")])
def test_balance_fail_normalized(api, v8_fake, django_capture_on_commit_callbacks, first9, code):
    with django_capture_on_commit_callbacks(execute=True):
        query_id = create(api, cpf=make_cpf(first9)).json()["id"]
    detail = api.get(f"/api/fgts/balance-queries/{query_id}/").json()
    assert detail["status"] == "fail" and detail["error"]["code"] == code and detail["error"]["message"]
    assert "Fiduciária" not in detail["error"]["message"]  # mensagem original só no log


def test_dedup_pending(api, v8_fake):
    first, second = create(api).json(), create(api, provider="BMS").json()
    assert first == second
    assert BalanceQuery.objects.count() == 1
    assert IntegrationLog.objects.filter(operation__startswith="fgts.balance.start").count() == 1
    assert create(api, provider="qi").json()["id"] != first["id"]  # outro provider é outra consulta


def test_refresh(api, v8_fake, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        query_id = create(api).json()["id"]
    with django_capture_on_commit_callbacks(execute=False):  # webhook ainda não chegou
        response = api.post(f"/api/fgts/balance-queries/{query_id}/refresh/")
    assert response.status_code == 202 and response.json() == {"id": query_id, "status": "pending"}
    assert BalanceQuery.objects.get(pk=query_id).amount is None


@pytest.mark.parametrize("body,message", [
    ({"cpf": "52998224724"}, "cpf: CPF inválido."),
    ({"provider": "xyz"}, "Selecione uma instituição financeira válida para este parceiro."),
    ({"provider": None}, "Selecione uma instituição financeira válida para este parceiro."),
])
def test_balance_validation(api, v8_fake, body, message):
    response = create(api, **body)
    assert response.status_code == 400
    assert response.json() == {"error": {"code": "INVALID_REQUEST", "message": message}}


def test_partner_not_enabled(api, settings):
    settings.ENABLED_PARTNERS = []
    response = create(api)
    assert response.status_code == 400 and response.json()["error"]["code"] == "PARTNER_NOT_AVAILABLE"


def test_detail_not_found(api):
    response = api.get("/api/fgts/balance-queries/00000000-0000-0000-0000-000000000000/")
    assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND"


# --- modos síncrono e polling ---------------------------------------------------

def test_sync_mode_records_success_immediately(api):
    registry.overrides["sync"] = partner("sync", MemoryAdapter(BalanceMode.SYNC))
    response = create(api, partner="sync", provider=None, cpf=CPF_SUCCESS)
    assert response.json()["status"] == "success"


def test_sync_mode_fail(api):
    registry.overrides["sync"] = partner("sync", MemoryAdapter(BalanceMode.SYNC))
    query_id = create(api, partner="sync", provider=None, cpf=CPF_FAIL).json()["id"]
    assert api.get(f"/api/fgts/balance-queries/{query_id}/").json()["error"]["code"] == "INSUFFICIENT_BALANCE"


def test_polling_mode_polls_until_result(api):
    adapter = MemoryAdapter(BalanceMode.POLLING, pending_polls=2)
    registry.overrides["poll"] = partner("poll", adapter)
    response = create(api, partner="poll", provider=None, cpf=CPF_SUCCESS)
    assert response.json()["status"] == "success"  # Celery eager: as 3 rodadas rodam na hora
    assert adapter.polls == 3


def test_polling_mode_gives_up(api, settings):
    settings.BALANCE_POLLING_MAX_ATTEMPTS = 3
    adapter = MemoryAdapter(BalanceMode.POLLING, pending_polls=100)
    registry.overrides["poll"] = partner("poll", adapter)
    query_id = create(api, partner="poll", provider=None, cpf=CPF_SUCCESS).json()["id"]
    assert adapter.polls == 3
    assert api.get(f"/api/fgts/balance-queries/{query_id}/").json()["error"]["code"] == "PARTNER_UNAVAILABLE"


def test_polling_backoff_is_capped(settings):
    from fgts.services import polling_delay

    settings.BALANCE_POLLING_BASE_DELAY_SECONDS, settings.BALANCE_POLLING_MAX_DELAY_SECONDS = 5, 60
    assert [polling_delay(a) for a in range(6)] == [5, 10, 20, 40, 60, 60]


def test_provider_given_to_partner_without_providers(api):
    registry.overrides["sync"] = partner("sync", MemoryAdapter(BalanceMode.SYNC))
    assert create(api, partner="sync", provider="bms", cpf=CPF_SUCCESS).status_code == 400


# --- tabelas e simulação ---------------------------------------------------------

def test_fee_tables(api, v8_fake):
    tables = api.get("/api/fgts/fee-tables/?partner=v8&provider=bms").json()
    assert [t["label"] for t in tables] == ["milhas", "turbo"]
    assert tables[0] == {"id": "13c4c16a-0ace-4cca-af52-323ddf2c0894", "label": "milhas", "monthly_rate": "1.8",
                         "annual_rate": "23.87205300", "is_default": True}


def _successful_query(api, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        return create(api).json()["id"]


def simulate(api, query_id, **body):
    return api.post("/api/fgts/simulations/", {"balance_query_id": query_id, "target_amount": 0,
                                               "installments": installments(3), **body},
                    content_type="application/json")


def test_simulation_success_uses_default_table(api, v8_fake, django_capture_on_commit_callbacks):
    response = simulate(api, _successful_query(api, django_capture_on_commit_callbacks))
    assert response.status_code == 201
    data = response.json()
    assert set(data) == {"id", "partner", "provider", "bank", "available_balance", "emission_amount", "iof", "tc", "cet",
                         "annual_cet", "monthly_rate", "total_balance", "total_installments"}
    assert data["monthly_rate"] == "1.800000" and data["total_installments"] == 3 and data["total_balance"] == "450.00"


def test_simulation_with_explicit_table(api, v8_fake, django_capture_on_commit_callbacks):
    query_id = _successful_query(api, django_capture_on_commit_callbacks)
    response = simulate(api, query_id, fee_table_id="8beaa78b-b7ba-4f48-853e-de9f322be42f")
    assert response.json()["monthly_rate"] == "1.990000"
    bad = simulate(api, query_id, fee_table_id="cd67cb02-c49d-457e-bfa9-a99316eb9dfe")  # inativa
    assert bad.status_code == 400 and bad.json()["error"]["message"] == "Tabela de juros inválida ou indisponível."


@pytest.mark.parametrize("n", [1, 11])
def test_simulation_installments_limits(api, v8_fake, django_capture_on_commit_callbacks, n):
    response = simulate(api, _successful_query(api, django_capture_on_commit_callbacks), installments=installments(n))
    assert response.status_code == 400
    assert response.json()["error"] == {"code": "INVALID_REQUEST", "message": "Informe entre 2 e 10 parcelas."}


def test_simulation_requires_successful_query(api, v8_fake):
    query_id = create(api).json()["id"]  # webhook não entregue: continua pending
    response = simulate(api, query_id)
    assert response.status_code == 409 and response.json()["error"]["code"] == "BALANCE_QUERY_NOT_READY"


def test_simulation_payload_validation(api):
    response = api.post("/api/fgts/simulations/", {"balance_query_id": "x", "installments": []},
                        content_type="application/json")
    assert response.status_code == 400 and response.json()["error"]["code"] == "INVALID_REQUEST"
