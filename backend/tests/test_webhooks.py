import json
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from core.models import InboundWebhook, IntegrationLog

pytestmark = pytest.mark.django_db
URL = "/webhooks/v8/clt-consult/s3cr3t/"


def post(client, payload, url=URL, raw=None):
    return client.post(url, raw if raw is not None else json.dumps(payload), content_type="application/json")


def test_duplicate_is_processed_once(client, v8_secret, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        post(client, {})
        assert post(client, {}).status_code == 200
    webhook = InboundWebhook.objects.get()
    assert webhook.duplicates == 1 and webhook.attempts == 1
    assert IntegrationLog.objects.filter(direction="inbound").count() == 2  # toda entrega é logada


@pytest.mark.parametrize("raw", ["", "{}", '{"url": "https://x"}', "não é json"])
def test_v8_url_validation_post_is_accepted(client, v8_secret, django_capture_on_commit_callbacks, raw):
    with django_capture_on_commit_callbacks(execute=True):
        assert post(client, None, raw=raw).status_code == 200
    assert InboundWebhook.objects.get().status == "ignored"


@pytest.mark.parametrize("url", ["/webhooks/v8/clt-consult/errado/", "/webhooks/xx/clt-consult/s3cr3t/",
                                 "/webhooks/v8/balance/s3cr3t/"])
def test_invalid_secret_partner_or_event_is_404(client, v8_secret, url):
    assert post(client, {}, url=url).status_code == 404
    assert not InboundWebhook.objects.exists()


def test_no_secret_configured_is_404(client, monkeypatch):
    monkeypatch.setenv("V8_WEBHOOK_SECRET", "")
    assert post(client, {}, url="/webhooks/v8/clt-consult/qualquer/").status_code == 404


def test_webhook_does_not_require_api_key_and_rejects_get(client, v8_secret):
    assert client.get(URL).status_code == 405


# --- management commands ---------------------------------------------------------

def type_credentials(monkeypatch, password="pw"):
    """Credenciais digitadas no terminal pelos comandos de gestão."""
    monkeypatch.setattr("builtins.input", lambda prompt: "ops@x.com")
    monkeypatch.setattr("core.management.partner_login.getpass", lambda prompt: password)


def test_register_webhooks(v8_secret, respx_mock, monkeypatch):
    type_credentials(monkeypatch)
    monkeypatch.setenv("V8_API_BASE_URL", "https://api.test")
    monkeypatch.setenv("V8_AUTH_URL", "https://auth.test/oauth/token")
    respx_mock.post("https://auth.test/oauth/token").respond(json={"access_token": "t", "expires_in": 86400})
    clt = respx_mock.post("https://api.test/user/webhook/private-consignment/consult").respond(json={})
    out = StringIO()
    call_command("partner_register_webhooks", "v8", "--base-url", "https://abc.ngrok.app/", stdout=out)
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
