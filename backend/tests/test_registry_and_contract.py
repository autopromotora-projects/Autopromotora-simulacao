import pytest

from integrations.base import registry
from integrations.base.contract_tests import FgtsAdapterContract
from integrations.base.types import BalanceMode

from .adapters import MemoryAdapter, MemoryHarness, partner


class TestSyncAdapterContract(FgtsAdapterContract):
    @pytest.fixture
    def adapter(self):
        return MemoryAdapter(BalanceMode.SYNC)

    @pytest.fixture
    def harness(self):
        return MemoryHarness()


class TestPollingAdapterContract(FgtsAdapterContract):
    @pytest.fixture
    def adapter(self):
        return MemoryAdapter(BalanceMode.POLLING)

    @pytest.fixture
    def harness(self):
        return MemoryHarness()


def test_registry_unknown_or_disabled_partner(settings):
    settings.ENABLED_PARTNERS = []
    with pytest.raises(registry.PartnerNotAvailable):
        registry.get_partner("v8")
    with pytest.raises(registry.PartnerNotAvailable):
        registry.get_partner("nao-existe")


def test_registry_overrides_and_product_filter(settings):
    settings.ENABLED_PARTNERS = []
    adapter = MemoryAdapter(BalanceMode.SYNC)
    registry.overrides["mem"] = partner("mem", adapter)
    assert [p.slug for p in registry.partners_for("fgts")] == ["mem"]
    assert registry.partners_for("clt") == []
    assert registry.get_adapter("fgts", "mem") is adapter
    with pytest.raises(registry.PartnerNotAvailable):
        registry.get_adapter("clt", "mem")


def test_env_login_on_first_use_and_after_expiry(settings, monkeypatch):
    from django.core.cache import cache

    from core.correlation import get_partner_session
    from integrations.base.errors import ErrorCode, PartnerError
    from integrations.base.registry import ENV_SESSION, PartnerInfo

    logins = []

    def login(username, password, client_id):
        logins.append((username, password, client_id))
        cache.set(f"tok:{get_partner_session()}", "t", 60)
        return get_partner_session()

    class Adapter:
        capabilities = "caps"

        def ping(self):
            if not cache.get(f"tok:{get_partner_session()}"):
                raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem token")
            return "pong"

    registry.overrides["acme"] = PartnerInfo(slug="acme", name="Acme", adapters={"fgts": Adapter}, login=login,
                                             login_fields=("client_id",))
    adapter = registry.get_adapter("fgts", "acme")
    assert adapter.capabilities == "caps"
    with pytest.raises(PartnerError) as exc:
        adapter.ping()
    assert "ACME_LOGIN, ACME_PASSWORD, ACME_CLIENT_ID" in exc.value.message

    monkeypatch.setenv("ACME_LOGIN", "u")
    monkeypatch.setenv("ACME_PASSWORD", "p")
    monkeypatch.setenv("ACME_CLIENT_ID", "c")
    assert adapter.ping() == "pong" and get_partner_session() == ENV_SESSION
    assert adapter.ping() == "pong" and len(logins) == 1  # token em cache: não entra de novo
    cache.clear()  # token expirou
    assert adapter.ping() == "pong" and logins == [("u", "p", "c")] * 2
