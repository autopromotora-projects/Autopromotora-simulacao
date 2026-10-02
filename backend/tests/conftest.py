import pytest

from integrations.base import registry


@pytest.fixture(autouse=True)
def _clean(settings):
    from django.core.cache import cache

    from core.correlation import set_partner_session

    cache.clear()
    set_partner_session(None)  # ContextVar sobrevive entre testes na mesma thread
    registry.overrides.clear()
    yield
    registry.overrides.clear()


@pytest.fixture
def api(client):
    """Cliente autenticado na API interna."""
    client.defaults["HTTP_X_INTERNAL_API_KEY"] = "test-api-key"
    return client


@pytest.fixture
def v8_session():
    """Sessão como a criada pelo login na página, com o token "tok-1" da V8."""
    from django.core.cache import cache

    from core.correlation import set_partner_session
    from integrations.v8.auth import session_key

    cache.set(session_key("sess"), "tok-1", 3600)
    set_partner_session("sess")


@pytest.fixture
def v8_fake(monkeypatch):
    from integrations.v8.fake import PARTNER

    registry.overrides["v8"] = PARTNER
    monkeypatch.setenv("V8_WEBHOOK_SECRET", "s3cr3t")


@pytest.fixture
def presenca_fake():
    from integrations.presenca.fake import PARTNER

    registry.overrides["presenca"] = PARTNER


@pytest.fixture
def v8_secret(monkeypatch):
    monkeypatch.setenv("V8_WEBHOOK_SECRET", "s3cr3t")
