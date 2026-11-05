"""Crédito do Trabalhador (CLT) do Banco Prata, bancarizadora Celcoin (supplier 18, a única ativa no produto 13).

Fluxo (mapeado na API real em 2026-11-04):
1. O cliente assina o termo IN138 na página da Prata. O link sai do portal da Prata (Consultar margem) e o próprio
   cliente assina, com o IP e a localização dele. Não assinamos em nome do cliente.
2. GET /private-payroll/celcoin/balance?document= devolve a margem (available_margin_amount). Sem termo: 404
   "Termo de autorização..."; com proposta aberta: 400 proposal_already_opened.
3. POST /private-payroll/celcoin/simulation {document, type, rate_id, amount}: amount = valor liberado. O prazo é
   o max_periods da tabela (uma tabela por prazo, com e sem seguro), então simulate escolhe a tabela pelo prazo.
O id da consulta é o próprio CPF: a Prata guarda a consulta por documento.
"""

from decimal import ROUND_DOWN, Decimal

from django.core.cache import cache

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, SimulationLimits, WebhookEvent,
)

from .client import dec

PRODUCT_ID = 13  # Crédito do Trabalhador
SUPPLIER_ID = 18  # Celcoin
TABLE_ID = "prata"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=True,
    min_installments=12,  # tabelas atuais: 12, 16, 18, 24 e 28 parcelas
    max_installments=28,
    consult_fields=frozenset()  # a consulta de saldo só usa o CPF,
)
# Cada GET de saldo pode consumir o limite diário de consultas da Prata: no máximo uma chamada por intervalo.
POLL_INTERVAL = 30
CENT = Decimal("0.01")


class PrataCltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="O Banco Prata não trabalha com instituição financeira.")
        # A primeira leitura (get_consult_result) já consulta o saldo; aqui só validamos a sessão do operador.
        self.client.request("clt.me", "GET", "/users/me")
        return ConsultResult(BalanceStatus.PENDING, request.cpf)

    def get_consult_result(self, external_id: str) -> ConsultResult:
        if not cache.add(f"partner:prata:poll:{external_id}", 1, POLL_INTERVAL):
            return ConsultResult(BalanceStatus.PENDING, external_id)
        try:
            balance = self.client.request("clt.balance", "GET", "/private-payroll/celcoin/balance",
                                          params={"document": external_id}) or {}
        except PartnerError as exc:
            if exc.code != ErrorCode.INVALID_REQUEST:
                raise
            text = (exc.original or "").lower()
            # Sem termo: o cliente precisa assinar pelo link do portal da Prata. Outros 4xx (ex.: proposta já aberta
            # no CLT) vão como UNKNOWN; a mensagem original fica no IntegrationLog.
            code = ErrorCode.CLIENT_NOT_AUTHORIZED if "termo de autoriza" in text else ErrorCode.UNKNOWN
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=code, error_message=exc.original)
        status = balance.get("status")
        if status in ("pending", "processing"):
            return ConsultResult(BalanceStatus.PENDING, external_id)
        margin = dec(balance.get("available_margin_amount"))
        if status not in ("success", "cache") or not balance.get("eligible"):
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message=balance.get("status_reason") or f"status={status}")
        if not margin or margin <= 0:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.INSUFFICIENT_BALANCE,
                                 error_message="sem margem disponível")
        return ConsultResult(BalanceStatus.SUCCESS, external_id, available_margin=margin, limits=SimulationLimits(
            CAPABILITIES.min_installments, CAPABILITIES.max_installments, None, None))

    def list_fee_tables(self, provider):
        # A tela escolhe a tabela padrão e o prazo; simulate troca para a tabela da Prata com aquele prazo.
        terms = tuple(sorted({r["max_periods"] for r in self._rates()}))
        return [FeeTable(TABLE_ID, "Banco Prata (tabela do prazo)", None, None, is_default=True,
                         installment_options=terms)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        rates = [r for r in self._rates() if r["max_periods"] == request.installments]
        if not rates:
            terms = ", ".join(str(n) for n in sorted({r["max_periods"] for r in self._rates()}))
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original=f"prazo {request.installments} sem tabela",
                               message=f"Prazo não disponível no Banco Prata. Prazos: {terms}.")
        rate = min(rates, key=lambda r: r.get("insurance_premium") or 0)  # sem seguro quando existir
        if request.installment_value is None:
            sim = self._simulate(request.consult_external_id, rate, request.disbursed_amount)
        else:
            # A Prata só simula pelo valor liberado e recusa parcelas fora da margem. Estimamos o valor pela Price
            # com a taxa da tabela, com folga (a 1ª parcela vence ~3 meses depois), e corrigimos uma vez pela proporção.
            # ponytail: o IOF não é exatamente linear; a parcela final varia centavos.
            i, n = dec(rate["monthly_rate"]) / 100, request.installments
            amount = (request.installment_value * (1 - (1 + i) ** -n) / i * Decimal("0.85")).quantize(CENT, ROUND_DOWN)
            first = self._simulate(request.consult_external_id, rate, amount)
            amount = (amount * request.installment_value / _installment(first)).quantize(CENT, ROUND_DOWN)
            sim = self._simulate(request.consult_external_id, rate, amount)
        periods = sim.get("periods") or []
        monthly = dec(sim.get("monthly_rate"))
        return CltSimulationResult(
            external_id=sim.get("id"),
            installments=len(periods) or request.installments,
            installment_value=_installment(sim),
            disbursed_amount=dec(sim.get("disbursed_issue_amount")),
            operation_amount=dec(sim.get("periods_total_amount")),
            issue_amount=dec(sim.get("issue_amount")),
            iof=dec(sim.get("iof_amount")),
            cet=(dec(sim.get("cet")) * 100) if sim.get("cet") is not None else None,  # fração mensal -> %
            monthly_rate=monthly * 100 if monthly is not None else None,
            first_due_date=None,
            bank="Banco Prata" + (" (com seguro)" if rate.get("insurance_premium") else ""),
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # sem webhook: o GET de saldo é a fonte da verdade

    def _rates(self) -> list[dict]:
        rates = self.client.request("clt.rates", "GET", f"/products/{PRODUCT_ID}/rates",
                                    params={"supplier_id": SUPPLIER_ID}) or []
        return [r for r in rates if isinstance(r, dict) and r.get("active") and r.get("max_periods")]

    def _simulate(self, cpf: str, rate: dict, amount: Decimal) -> dict:
        try:
            return self.client.request("clt.simulate", "POST", "/private-payroll/celcoin/simulation", json={
                "document": cpf, "type": "net_amount", "rate_id": rate["id"], "amount": float(amount),
            }) or {}
        except PartnerError as exc:
            if exc.code == ErrorCode.INVALID_REQUEST and exc.message:  # regra de negócio: mostra a da Prata
                raise PartnerError(ErrorCode.CREDIT_REJECTED, original=exc.original, message=exc.message) from exc
            raise


def _installment(sim: dict) -> Decimal:
    periods = sim.get("periods") or []
    value = dec(periods[0].get("amount")) if periods else None
    if not value:
        raise PartnerError(ErrorCode.UNKNOWN, original=f"simulação sem parcelas: {sim.get('id')}")
    return value
