import json
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from core.models import InboundWebhook, IntegrationLog
from fgts.models import BalanceQuery
from integrations.v8.fake import webhook_payload

from .helpers import make_cpf

pytestmark = pytest.mark.django_db
CPF = make_cpf("529982247")
URL = "/webhooks/v8/balance/s3cr3t/"


def post(client, payload, url=URL, raw=None):
    return client.post(url, raw if raw is not None else json.dumps(payload), content_type="application/json")


@pytest.fixture
def pending():
    return BalanceQuery.objects.create(partner="v8", provider="bms", cpf=CPF)


def deliver(client, capture, payload, **kw):
    with capture(execute=True):
        return post(client, payload, **kw)


def test_success(client, v8_secret, pending, django_capture_on_commit_callbacks):
    payload = webhook_payload(CPF, "bms")
    assert deliver(client, django_capture_on_commit_callbacks, payload).status_code == 200
    pending.refresh_from_db()
    assert pending.status == "success" and pending.external_id == f"fake-bms-{CPF}" and len(pending.installments) == 7
    log = IntegrationLog.objects.get(direction="inbound")
    assert CPF not in json.dumps(log.request_body) and log.request_body["documentNumber"] == "529.***.***-25"
    assert InboundWebhook.objects.get().status == "processed"


def test_fail(client, v8_secret, pending, django_capture_on_commit_callbacks):
    payload = {**webhook_payload(make_cpf("900000001"), "bms"), "documentNumber": CPF}
    deliver(client, django_capture_on_commit_callbacks, payload)
    pending.refresh_from_db()
    assert pending.status == "fail" and pending.error_code == "CLIENT_NOT_AUTHORIZED"
    # mensagem original da V8 preservada no log, mascarada
    assert "Fiduciária" in json.dumps(IntegrationLog.objects.get(direction="inbound").request_body, ensure_ascii=False)


def test_duplicate_is_processed_once(client, v8_secret, pending, django_capture_on_commit_callbacks):
    payload = webhook_payload(CPF, "bms")
    deliver(client, django_capture_on_commit_callbacks, payload)
    pending.refresh_from_db()
    first_update = pending.updated_at
    assert deliver(client, django_capture_on_commit_callbacks, payload).status_code == 200
    webhook = InboundWebhook.objects.get()
    assert webhook.duplicates == 1 and webhook.attempts == 1
    pending.refresh_from_db()
    assert pending.updated_at == first_update
    assert IntegrationLog.objects.filter(direction="inbound").count() == 2  # toda entrega é logada


def test_late_webhook_does_not_override_final_result(client, v8_secret, pending, django_capture_on_commit_callbacks):
    deliver(client, django_capture_on_commit_callbacks, webhook_payload(CPF, "bms"))
    fail = {**webhook_payload(make_cpf("900000001"), "bms"), "documentNumber": CPF}
    deliver(client, django_capture_on_commit_callbacks, fail)
    pending.refresh_from_db()
    assert pending.status == "success"


@pytest.mark.parametrize("raw", ["", "{}", '{"url": "https://x"}', "não é json"])
def test_v8_url_validation_post_is_accepted(client, v8_secret, django_capture_on_commit_callbacks, raw):
    with django_capture_on_commit_callbacks(execute=True):
        assert post(client, None, raw=raw).status_code == 200
    assert InboundWebhook.objects.get().status == "ignored"


@pytest.mark.parametrize("url", ["/webhooks/v8/balance/errado/", "/webhooks/xx/balance/s3cr3t/",
                                 "/webhooks/v8/proposal/s3cr3t/"])
def test_invalid_secret_partner_or_event_is_404(client, v8_secret, url):
    assert post(client, {}, url=url).status_code == 404
    assert not InboundWebhook.objects.exists()


def test_no_secret_configured_is_404(client, monkeypatch):
    monkeypatch.setenv("V8_WEBHOOK_SECRET", "")
    assert post(client, {}, url="/webhooks/v8/balance/qualquer/").status_code == 404


def test_webhook_does_not_require_api_key_and_rejects_get(client, v8_secret):
    assert client.get(URL).status_code == 405


# --- management commands ---------------------------------------------------------

def type_credentials(monkeypatch, password="pw"):
    """Credenciais digitadas no terminal pelos comandos de gestão."""
    monkeypatch.setattr("builtins.input", lambda prompt: "ops@x.com")
    monkeypatch.setattr("core.management.partner_login.getpass", lambda prompt: password)
    monkeypatch.setenv("V8_AUDIENCE", "aud")  # este fica no .env


def test_register_webhooks(v8_secret, respx_mock, monkeypatch):
    type_credentials(monkeypatch)
    monkeypatch.setenv("V8_API_BASE_URL", "https://api.test")
    monkeypatch.setenv("V8_AUTH_URL", "https://auth.test/oauth/token")
    respx_mock.post("https://auth.test/oauth/token").respond(json={"access_token": "t", "expires_in": 86400})
    route = respx_mock.post("https://api.test/user/webhook/balance").respond(json={})
    clt = respx_mock.post("https://api.test/user/webhook/private-consignment/consult").respond(json={})
    out = StringIO()
    call_command("partner_register_webhooks", "v8", "--base-url", "https://abc.ngrok.app/", stdout=out)
    assert json.loads(route.calls[0].request.content) == {"url": "https://abc.ngrok.app/webhooks/v8/balance/s3cr3t/"}
    assert json.loads(clt.calls[0].request.content) == {
        "url": "https://abc.ngrok.app/webhooks/v8/clt-consult/s3cr3t/"}
    assert "s3cr3t" not in out.getvalue()


def test_check_auth(v8_secret, respx_mock, monkeypatch):
    type_credentials(monkeypatch)
    monkeypatch.setenv("V8_AUTH_URL", "https://auth.test/oauth/token")
    respx_mock.post("https://auth.test/oauth/token").respond(401, json={"error": "access_denied"})
    with pytest.raises(CommandError, match="PARTNER_AUTH_ERROR"):
        call_command("partner_check_auth", "v8")
    respx_mock.post("https://auth.test/oauth/token").respond(json={"access_token": "t", "expires_in": 86400})
    out = StringIO()
    call_command("partner_check_auth", "v8", stdout=out)
    assert "OK" in out.getvalue()
