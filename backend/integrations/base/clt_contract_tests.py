"""Suíte de contrato que TODO adaptador CLT precisa passar (mesmo uso de contract_tests.py).

outcome é sempre "success", "fail" ou "unavailable".
"""

from datetime import date
from decimal import Decimal
from typing import Protocol

import pytest

from .clt import CltAdapter
from .errors import ErrorCode, PartnerError
from .types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, Device,
    FeeTable, Phone,
)


class CltContractHarness(Protocol):
    provider: str | None

    def cpf(self, outcome: str) -> str: ...
    def arrange(self, outcome: str) -> None: ...
    def arrange_catalog(self) -> None: ...
    def webhook(self, outcome: str, external_id: str, cpf: str) -> tuple[str, dict]: ...


def consult_request(cpf: str, provider: str | None) -> ConsultRequest:
    return ConsultRequest(
        cpf=cpf, provider=provider, name="Fulano de Tal", gender="male", birth_date=date(1990, 1, 31),
        email="fulano@example.com", phone=Phone("55", "11", "987654321"),
        device=Device("Linux", "Chrome", "navegador", "desktop"),
    )


def run_consult_flow(adapter: CltAdapter, harness: CltContractHarness, outcome: str) -> ConsultResult:
    cpf = harness.cpf(outcome)
    harness.arrange(outcome)
    started = adapter.start_consult(consult_request(cpf, harness.provider))
    if adapter.capabilities.balance_mode == BalanceMode.SYNC:
        return started
    assert started.status == BalanceStatus.PENDING and started.external_id
    if adapter.capabilities.balance_mode == BalanceMode.POLLING:
        return adapter.get_consult_result(started.external_id)
    event, payload = harness.webhook(outcome, started.external_id, cpf)
    return adapter.parse_webhook(event, payload).consult


@pytest.mark.django_db
class CltAdapterContract:
    def test_capabilities(self, adapter):
        caps = adapter.capabilities
        assert "clt" in caps.products
        assert isinstance(caps.balance_mode, BalanceMode)
        assert all(p.slug == p.slug.lower() for p in caps.providers)

    def test_consult_success(self, adapter, harness):
        result = run_consult_flow(adapter, harness, "success")
        assert result.status == BalanceStatus.SUCCESS
        assert result.limits and 1 <= result.limits.installments_min <= result.limits.installments_max
        # Margem da parcela ou, para parceiros que só informam o limite do empréstimo, limits.value_max.
        assert (result.available_margin or result.limits.value_max or 0) > 0
        assert result.available_margin is None or isinstance(result.available_margin, Decimal)

    def test_consult_fail_has_normalized_code(self, adapter, harness):
        result = run_consult_flow(adapter, harness, "fail")
        assert result.status == BalanceStatus.FAIL
        assert result.error_code in set(ErrorCode)

    def test_unavailable_raises_partner_error(self, adapter, harness):
        harness.arrange("unavailable")
        with pytest.raises(PartnerError) as exc:
            adapter.start_consult(consult_request(harness.cpf("unavailable"), harness.provider))
        assert exc.value.code == ErrorCode.PARTNER_UNAVAILABLE

    def test_unknown_provider_is_invalid_request(self, adapter):
        if not adapter.capabilities.providers:
            pytest.skip("parceiro sem providers")
        with pytest.raises(PartnerError) as exc:
            adapter.start_consult(consult_request("52998224725", "provider-inexistente"))
        assert exc.value.code == ErrorCode.INVALID_REQUEST

    def test_fee_tables(self, adapter, harness):
        harness.arrange_catalog()
        tables = adapter.list_fee_tables(harness.provider)
        assert tables and all(isinstance(t, FeeTable) and t.id for t in tables)
        assert all(isinstance(n, int) for t in tables for n in t.installment_options)

    @pytest.mark.parametrize("by", ["disbursed_amount", "installment_value"])
    def test_simulate(self, adapter, harness, by):
        consult = run_consult_flow(adapter, harness, "success")
        harness.arrange_catalog()
        table = adapter.list_fee_tables(harness.provider)[0]
        amounts = {"disbursed_amount": None, "installment_value": None, by: Decimal("1000.00")}
        result = adapter.simulate(CltSimulationRequest(
            consult_external_id=consult.external_id, provider=harness.provider, fee_table_id=table.id,
            installments=(table.installment_options or (12,))[0], **amounts,
        ))
        assert isinstance(result, CltSimulationResult)
        assert isinstance(result.installment_value, Decimal) and result.installment_value > 0

    @pytest.mark.parametrize("payload", [None, {}, {"type": "webhook.test"}, {"type": "evento.desconhecido"}])
    def test_parse_webhook_ignores_unexpected_payloads(self, adapter, payload):
        assert adapter.parse_webhook("clt-consult", payload).ignored
