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
def operator(db):
    """Operador 1 (sessão do parceiro "op:1"), sem nenhum banco conectado."""
    from django.contrib.auth.hashers import make_password

    from core.models import Operator

    return Operator.objects.create(pk=1, cpf="52998224725", password=make_password("senha-do-sistema"))


@pytest.fixture
def api(client, operator):
    """Cliente autenticado na API interna e logado como o operador 1."""
    from django.core.cache import cache

    cache.set("operator:auth:tok-op", operator.pk, None)
    client.defaults["HTTP_X_INTERNAL_API_KEY"] = "test-api-key"
    client.defaults["HTTP_X_OPERATOR_SESSION"] = "tok-op"
    return client


@pytest.fixture
def connect(operator):
    """Salva o login do operador 1 em um banco: connect("v8", "u", "p", client_id="c")."""
    from core import operators

    return lambda slug, login="u", senha="p", **extras: operators.save_credential(
        operator.pk, slug, {"login": login, "senha": senha, "extras": extras})


@pytest.fixture
def v8_session():
    """Sessão do operador 1 (fixture operator) com o token "tok-1" da V8."""
    from django.core.cache import cache

    from core.correlation import set_partner_session
    from integrations.v8.auth import session_key

    cache.set(session_key("op:1"), "tok-1", 3600)
    set_partner_session("op:1")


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
