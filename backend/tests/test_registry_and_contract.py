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
