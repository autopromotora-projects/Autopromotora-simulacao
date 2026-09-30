"""Suíte de contrato que TODO adaptador FGTS precisa passar.

Uso (em tests/):

    class TestMeuParceiro(FgtsAdapterContract):
        @pytest.fixture
        def adapter(self): ...
        @pytest.fixture
        def harness(self): ...   # implementa ContractHarness

outcome é sempre "success", "fail" ou "unavailable".
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

import pytest

from .errors import ErrorCode, PartnerError
from .fgts import FgtsAdapter
from .types import BalanceMode, BalanceResult, BalanceStatus, FeeTable, Installment, SimulationRequest, SimulationResult


class ContractHarness(Protocol):
    provider: str | None

    def cpf(self, outcome: str) -> str: ...
    def arrange(self, outcome: str, cpf: str, provider: str | None) -> None: ...
    def arrange_catalog(self, provider: str | None) -> None: ...
    def webhook(self, outcome: str, cpf: str, provider: str | None) -> tuple[str, dict]: ...


def run_balance_flow(adapter: FgtsAdapter, harness: ContractHarness, outcome: str) -> BalanceResult:
    """Executa o fluxo completo de saldo conforme o balance_mode do adaptador."""
    cpf, provider = harness.cpf(outcome), harness.provider
    harness.arrange(outcome, cpf, provider)
    started = adapter.start_balance_query(cpf, provider)
    mode = adapter.capabilities.balance_mode
    if mode == BalanceMode.SYNC:
        return started
    assert started.status == BalanceStatus.PENDING
    if mode == BalanceMode.WEBHOOK:
        event, payload = harness.webhook(outcome, cpf, provider)
        return adapter.parse_webhook(event, payload).balance
    return adapter.get_balance_result(cpf, provider)


@pytest.mark.django_db
class FgtsAdapterContract:
    def test_capabilities(self, adapter):
        caps = adapter.capabilities
        assert "fgts" in caps.products
        assert isinstance(caps.balance_mode, BalanceMode)
        assert 1 <= caps.min_installments <= caps.max_installments
        assert all(p.slug == p.slug.lower() for p in caps.providers)

    def test_balance_success(self, adapter, harness):
        result = run_balance_flow(adapter, harness, "success")
        assert result.status == BalanceStatus.SUCCESS
        assert result.cpf == harness.cpf("success")
        assert result.provider == harness.provider
        assert isinstance(result.amount, Decimal) and result.amount > 0
        assert result.installments
        assert all(isinstance(i, Installment) and isinstance(i.due_date, date) and isinstance(i.amount, Decimal)
                   for i in result.installments)

    def test_balance_fail_has_normalized_code(self, adapter, harness):
        result = run_balance_flow(adapter, harness, "fail")
        assert result.status == BalanceStatus.FAIL
        assert result.error_code in set(ErrorCode)
        assert result.error_message

    def test_unavailable_raises_partner_error(self, adapter, harness):
        cpf = harness.cpf("unavailable")
        harness.arrange("unavailable", cpf, harness.provider)
        with pytest.raises(PartnerError) as exc:
            adapter.start_balance_query(cpf, harness.provider)
        assert exc.value.code == ErrorCode.PARTNER_UNAVAILABLE

    def test_unknown_provider_is_invalid_request(self, adapter):
        if not adapter.capabilities.providers:
            pytest.skip("parceiro sem providers")
        with pytest.raises(PartnerError) as exc:
            adapter.start_balance_query("52998224725", "provider-inexistente")
        assert exc.value.code == ErrorCode.INVALID_REQUEST

    def test_clear_balance_cache(self, adapter, harness):
        cpf = harness.cpf("success")
        harness.arrange("success", cpf, harness.provider)
        adapter.clear_balance_cache(cpf, harness.provider)  # não levanta

    def test_fee_tables(self, adapter, harness):
        harness.arrange_catalog(harness.provider)
        tables = adapter.list_fee_tables(harness.provider)
        assert all(isinstance(t, FeeTable) and t.id for t in tables)
        if adapter.capabilities.requires_fee_table:
            assert tables

    def test_simulate(self, adapter, harness):
        balance = run_balance_flow(adapter, harness, "success")
        harness.arrange_catalog(harness.provider)
        tables = adapter.list_fee_tables(harness.provider)
        n = adapter.capabilities.min_installments
        result = adapter.simulate(
            SimulationRequest(
                cpf=balance.cpf,
                provider=harness.provider,
                balance_external_id=balance.external_id,
                fee_table_id=tables[0].id if tables else None,
                target_amount=Decimal("0"),
                installments=tuple(
                    Installment(date.today() + timedelta(days=365 * (i + 1)), Decimal("100.00")) for i in range(n)
                ),
            )
        )
        assert isinstance(result, SimulationResult)
        assert isinstance(result.emission_amount, Decimal) and result.emission_amount > 0

    @pytest.mark.parametrize("payload", [None, {}, {"url": "https://x"}, {"type": "evento.desconhecido"}])
    def test_parse_webhook_ignores_unexpected_payloads(self, adapter, payload):
        assert adapter.parse_webhook("balance", payload).balance is None
