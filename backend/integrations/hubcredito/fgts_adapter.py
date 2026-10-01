"""FGTS da Hub de Crédito.

A Hub não separa saldo e simulação: POST /proposta/simulacaoFGTSBancarizador devolve uma simulação pronta por
tabela comercial. O saldo vem dessa resposta (SYNC) e simulate() chama a mesma rota e escolhe a tabela.
"""

from datetime import date
from decimal import Decimal

from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.fgts import FgtsAdapter
from integrations.base.types import (
    BalanceMode, BalanceResult, BalanceStatus, FeeTable, Installment, PartnerCapabilities, Provider,
    SimulationRequest, SimulationResult, WebhookEvent,
)

CAPABILITIES = PartnerCapabilities(
    products=frozenset({"fgts"}),
    # VERIFICAR COM HUB: bancarizadores vêm por loja no login (lojasAtivas[].bancarizadores); a doc cita BMP e J17.
    providers=(Provider("bmp", "BMP"), Provider("j17", "J17")),
    balance_mode=BalanceMode.SYNC,
    requires_fee_table=False,
    min_installments=1,
    max_installments=10,
)


def dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


class HubCreditoFgtsAdapter(FgtsAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def _provider(self, provider: str | None) -> str:
        if provider not in self.capabilities.provider_slugs():
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Instituição financeira inválida para a Hub de Crédito.")
        return provider.upper()

    def _simulations(self, cpf: str, provider: str | None) -> list[dict]:
        value = self.client.request("fgts.simulate", "POST", "/proposta/simulacaoFGTSBancarizador", json={
            "cpfCliente": cpf, "lojaId": self.client.session()["loja_id"], "bancarizador": self._provider(provider),
        }) or []
        ok = [s for s in value if not s.get("hasError")]
        if not ok:
            message = "; ".join(s.get("errorMessage") or "" for s in value) or "sem simulações"
            raise PartnerError(ErrorCode.INVALID_REQUEST, original=message)
        return sorted(ok, key=lambda s: s.get("ordenacao") or 0)

    def start_balance_query(self, cpf, provider):
        self._provider(provider)
        try:
            sims = self._simulations(cpf, provider)
        except PartnerError as exc:
            if exc.code in (ErrorCode.PARTNER_UNAVAILABLE, ErrorCode.PARTNER_AUTH_ERROR):
                raise
            return BalanceResult(BalanceStatus.FAIL, cpf, provider, error_code=exc.code, error_message=exc.original)
        best = sims[0]
        # A soma das amortizações é o valor bloqueado: cada uma é a parcela do saque-aniversário daquele ano.
        installments = tuple(Installment(date.fromisoformat(p["dataVencimento"][:10]), dec(p["amortizacao"]))
                             for p in best.get("parcelas") or [])
        return BalanceResult(BalanceStatus.SUCCESS, cpf, provider, amount=dec(best.get("valorBloqueado")),
                             installments=installments)

    def get_balance_result(self, cpf, provider):
        return self.start_balance_query(cpf, provider)

    def clear_balance_cache(self, cpf, provider):
        pass  # a Hub não tem cache de saldo exposto

    def list_fee_tables(self, provider):
        lojista_id = self.client.session()["lojista_id"]
        value = self.client.request("fgts.fee_tables", "GET", "/Proposta/tabelas", params={"lojistaId": lojista_id})
        return [FeeTable(id=str(t["id"]), label=t["descricao"], monthly_rate=None, annual_rate=None)
                for t in value or [] if t.get("ativo")]

    def simulate(self, request: SimulationRequest):
        # ponytail: a Hub ignora valor e parcelas escolhidos; devolve a simulação fechada da tabela.
        sims = self._simulations(request.cpf, request.provider)
        sim = next((s for s in sims if str(s.get("tabelaComercial")) == request.fee_table_id), None)
        if request.fee_table_id and sim is None:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Tabela indisponível para este cliente na Hub de Crédito.")
        sim = sim or sims[0]
        parcelas = sim.get("parcelas") or [{}]
        return SimulationResult(
            external_id=sim.get("simulacaoId"),
            available_balance=dec(sim.get("valorCliente")),
            emission_amount=dec(sim.get("valorbruto")),
            iof=None,
            tc=dec(sim.get("valorTac")),
            cet=None,
            annual_cet=None,
            monthly_rate=dec(parcelas[0].get("taxaFinanciamento")),
            total_balance=dec(sim.get("valorBloqueado")),
            total_installments=sim.get("quantidadeParcelas"),
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()
