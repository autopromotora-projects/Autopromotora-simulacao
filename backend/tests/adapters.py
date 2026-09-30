"""Adaptadores de teste em memória para os modos SYNC e POLLING."""

from datetime import date
from decimal import Decimal

from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.fgts import FgtsAdapter
from integrations.base.registry import PartnerInfo
from integrations.base.types import (
    BalanceMode, BalanceResult, BalanceStatus, FeeTable, Installment, PartnerCapabilities, SimulationResult,
    WebhookEvent,
)

CPF_SUCCESS, CPF_FAIL, CPF_UNAVAILABLE = "52998224725", "11144477735", "39053344705"


class MemoryAdapter(FgtsAdapter):
    """Resultado decidido pelo CPF. No polling, fica `pending` por `pending_polls` chamadas."""

    def __init__(self, mode: BalanceMode, pending_polls: int = 0):
        self.capabilities = PartnerCapabilities(
            products=frozenset({"fgts"}), providers=(), balance_mode=mode,
            requires_fee_table=False, min_installments=1, max_installments=10,
        )
        self.pending_polls = pending_polls
        self.polls = 0

    def _final(self, cpf, provider):
        if cpf == CPF_FAIL:
            return BalanceResult(BalanceStatus.FAIL, cpf, provider, error_code=ErrorCode.INSUFFICIENT_BALANCE,
                                 error_message="Sem saldo")
        return BalanceResult(BalanceStatus.SUCCESS, cpf, provider, external_id=f"bal-{cpf}", amount=Decimal("300.00"),
                             installments=(Installment(date(2030, 1, 1), Decimal("300.00")),))

    def start_balance_query(self, cpf, provider):
        if provider is not None:
            raise PartnerError(ErrorCode.INVALID_REQUEST)
        if cpf == CPF_UNAVAILABLE:
            raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE)
        if self.capabilities.balance_mode == BalanceMode.SYNC:
            return self._final(cpf, provider)
        return BalanceResult(BalanceStatus.PENDING, cpf, provider)

    def get_balance_result(self, cpf, provider):
        self.polls += 1
        if self.polls <= self.pending_polls:
            return BalanceResult(BalanceStatus.PENDING, cpf, provider)
        return self._final(cpf, provider)

    def clear_balance_cache(self, cpf, provider):
        pass

    def list_fee_tables(self, provider):
        return [FeeTable("t1", "Padrão", Decimal("1.8"), Decimal("23.87"), True)]

    def simulate(self, request):
        total = sum(i.amount for i in request.installments)
        return SimulationResult("sim-1", total, total * Decimal("0.8"), Decimal("1"), Decimal("0"), Decimal("2"),
                                Decimal("26"), Decimal("1.8"), total, len(request.installments))

    def parse_webhook(self, event, payload):
        return WebhookEvent()


class MemoryHarness:
    provider = None

    def cpf(self, outcome):
        return {"success": CPF_SUCCESS, "fail": CPF_FAIL, "unavailable": CPF_UNAVAILABLE}[outcome]

    def arrange(self, outcome, cpf, provider):
        pass

    def arrange_catalog(self, provider):
        pass

    def webhook(self, outcome, cpf, provider):
        raise AssertionError("adaptador sem webhook")


def partner(slug: str, adapter: MemoryAdapter) -> PartnerInfo:
    return PartnerInfo(slug=slug, name=slug.title(), adapters={"fgts": lambda: adapter})
