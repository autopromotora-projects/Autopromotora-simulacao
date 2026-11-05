"""Crédito Privado CLT da Lotus Mais (docs: lotusmais.readme.io/reference/fluxo-clt).

Fluxo: POST /clt/proposal-lead -> o tomador autoriza o consentimento eSocial no shortLink (página da Lotus) ->
análise de crédito -> CREDIT_ANALYSIS_APPROVED com maxLoan -> POST /pre-simulation {loanAmount em centavos} devolve
as opções de parcela. Usamos o GET /details como fonte da verdade (POLLING), sem o webhook CLT_PROPOSAL_UPDATED.
A Lotus não informa a margem, só o limite de empréstimo (maxLoan): ele vai em limits.value_max.
"""

from decimal import ROUND_DOWN, Decimal

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, SimulationLimits, WebhookEvent,
)

from .client import dec

TABLE_ID = "lotus"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=True,
    # VERIFICAR COM LOTUS: os prazos só aparecem na pré-simulação; não há faixa antes dela.
    min_installments=1,
    max_installments=48,
    consult_fields=frozenset({"name", "birth_date", "phone"}),
)
APPROVED = "CREDIT_ANALYSIS_APPROVED"
AWAITING_CONSENT = "WAITING_AGREEMENT_REQUEST"
FAILED = {
    "CREDIT_ANALYSIS_REPROVED": ErrorCode.CREDIT_REJECTED,
    "REFUSED": ErrorCode.CREDIT_REJECTED,
    "CONSENT_REJECTED": ErrorCode.CLIENT_NOT_AUTHORIZED,
    "EXPIRED": ErrorCode.UNKNOWN,
    "CANCELED": ErrorCode.UNKNOWN,
    "REGISTRATION_FAILED": ErrorCode.UNKNOWN,
}
# Demais status (PENDING_PARTNER_INTEGRATION, APPROVED_AGREEMENT, WAITING_CREDIT_ANALYSIS, IN_REVIEW…): pendente.
CENT = Decimal("0.01")


def _cents(value: Decimal) -> int:
    return int((value / CENT).to_integral_value(ROUND_DOWN))


class LotusCltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="A Lotus não trabalha com instituição financeira.")
        value = self.client.request("clt.proposal_lead", "POST", "/clt/proposal-lead", json={
            "name": request.name, "cpf": request.cpf, "phone": f"{request.phone.area_code}{request.phone.number}",
            "birthDate": request.birth_date.isoformat(),
        }) or {}
        # A doc mostra {"proposalId"}, mas a API de produção responde {"results": [{"success", "proposal": {...}}]}.
        if results := value.get("results"):
            first = results[0] if isinstance(results, list) and results else {}
            if not first.get("success"):
                message = first.get("message")
                raise PartnerError(ErrorCode.INVALID_REQUEST, original=f"proposta recusada: {value!r}",
                                   message=message if isinstance(message, str) and message else None)
            value = first.get("proposal") or {}
        if not value.get("proposalId"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"proposta sem id: {value!r}")
        return ConsultResult(BalanceStatus.PENDING, value["proposalId"])

    def get_consult_result(self, external_id: str) -> ConsultResult:
        proposal = self._details(external_id)
        status = proposal.get("status")
        if status in FAILED:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=FAILED[status],
                                 error_message=proposal.get("errorMessage") or status)
        max_loan = dec(proposal.get("maxLoan"))
        if status != APPROVED:
            url = proposal.get("shortLink") if status == AWAITING_CONSENT else None
            return ConsultResult(BalanceStatus.PENDING, external_id, action_url=url)
        if not max_loan:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message="análise aprovada sem limite (maxLoan)")
        return ConsultResult(BalanceStatus.SUCCESS, external_id, limits=SimulationLimits(
            CAPABILITIES.min_installments, CAPABILITIES.max_installments, None, max_loan * CENT))

    def list_fee_tables(self, provider):
        # A Lotus devolve as opções por cliente na pré-simulação: uma tabela única; simulate escolhe o prazo.
        return [FeeTable(TABLE_ID, "Lotus (opções da pré-simulação)", None, None, is_default=True)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        proposal_id = request.consult_external_id
        max_loan = int(dec(self._details(proposal_id).get("maxLoan")) or 0)  # em centavos
        if request.installment_value is None:
            loan = _cents(request.disbursed_amount)
            if loan > max_loan:
                limit = f"{max_loan / 100:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
                raise PartnerError(ErrorCode.CREDIT_REJECTED, original=f"loanAmount {loan} > maxLoan {max_loan}",
                                   message=f"Valor acima do limite da Lotus (R$ {limit}).")
            option = self._option(proposal_id, loan, request.installments)
        else:
            # A Lotus só simula pelo valor do empréstimo. A parcela é proporcional ao valor (Price), então simulamos
            # o limite e escalamos o valor para a parcela pedida.
            # ponytail: proporção aproximada (o IOF não é exatamente linear); a parcela final pode variar centavos.
            option = self._option(proposal_id, max_loan, request.installments)
            full = dec(option["installmentsValue"])
            if request.installment_value < full:
                loan = int(max_loan * request.installment_value / full)
                option = self._option(proposal_id, loan, request.installments)
        n, value = option["installments"], dec(option["installmentsValue"])
        return CltSimulationResult(
            external_id=option.get("id"),
            installments=n,
            installment_value=value,
            disbursed_amount=dec(option.get("totalTransfer")),
            operation_amount=(value * n).quantize(CENT) if value is not None else None,
            issue_amount=None,
            iof=dec(option.get("iof")),
            cet=None,
            monthly_rate=dec(option.get("monthlyInterestRate")),
            first_due_date=None,
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # sem webhook: o GET /details é a fonte da verdade

    def _details(self, proposal_id: str) -> dict:
        return self.client.request("clt.details", "GET", f"/clt/proposals/{proposal_id}/details") or {}

    def _option(self, proposal_id: str, loan_cents: int, installments: int) -> dict:
        body = self.client.request("clt.pre_simulation", "POST", f"/clt/proposals/{proposal_id}/pre-simulation",
                                   json={"loanAmount": loan_cents}) or {}
        options = body.get("installmentsData") or []
        option = next((o for o in options if o.get("installments") == installments), None)
        if option is None:
            prazos = ", ".join(str(n) for n in sorted({o.get("installments") for o in options})) or "nenhum"
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original=f"prazo {installments} fora das opções",
                               message=f"Prazo não disponível na Lotus. Prazos ofertados: {prazos}.")
        # O total transferido vem por opção; versões antigas da resposta só o traziam no nível de cima.
        return {"totalTransfer": body.get("totalTransfer"), "iof": body.get("iof"), **option}
