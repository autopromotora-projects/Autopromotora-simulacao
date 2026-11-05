"""Consignado Trabalhador (CLT) do C6 Bank, Manual API V30.

Fluxo: POST /marketplace/authorization/generate-liveness (link para o cliente autorizar a consulta) ->
POST /marketplace/authorization/status até AUTORIZADO -> POST /marketplace/worker-payroll-loan-offers (oferta) ->
POST .../simulation (V2) -> POST .../include (digitação da proposta).
O C6 não tem webhook nem id de consulta: tudo é por CPF, então o CPF é o external_id da consulta (POLLING).
"""

from datetime import date
from decimal import Decimal

from django.core.cache import cache

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, ProposalRequest, SimulationLimits, WebhookEvent,
)

TABLE_ID = "c6"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=True,
    min_installments=1,  # VERIFICAR COM C6: prazo mínimo; o manual só traz o máximo (quantidade_parcelas da oferta)
    max_installments=48,
    proposal=True,
    consult_fields=frozenset({"name", "birth_date", "phone"}),
)
AUTHORIZED, DENIED = "AUTORIZADO", "NAO_AUTORIZADO"  # e AGUARDANDO_AUTORIZACAO: segue pendente
ACCOUNT_TYPES = {"checking": "ContaCorrenteIndividual", "savings": "ContaPoupancaIndividual",
                 "salary": "ContaSalario"}
LINK_TTL = 24 * 3600


def _link_key(cpf: str) -> str:
    return f"partner:c6:clt:link:{cpf}"


def _dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


class C6CltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="O C6 não trabalha com instituição financeira.")
        if self._status(request.cpf)["status"] == AUTHORIZED:  # autorização ainda vigente: não manda link de novo
            return ConsultResult(BalanceStatus.PENDING, request.cpf)
        value = self.client.request("clt.authorization", "/marketplace/authorization/generate-liveness",
                                    "authorization_generate_liveness_v1", {
                                        "nome": request.name, "cpf": request.cpf,
                                        "data_nascimento": request.birth_date.isoformat(),
                                        "telefone": {"numero": request.phone.number,
                                                     "codigo_area": request.phone.area_code},
                                    }) or {}
        if not value.get("link"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"autorização sem link: {value!r}")
        cache.set(_link_key(request.cpf), value["link"], LINK_TTL)
        return ConsultResult(BalanceStatus.PENDING, request.cpf, action_url=value["link"])

    def get_consult_result(self, external_id: str) -> ConsultResult:
        cpf = external_id
        status = self._status(cpf)
        if status["status"] == DENIED:
            return ConsultResult(BalanceStatus.FAIL, cpf, error_code=ErrorCode.CLIENT_NOT_AUTHORIZED,
                                 error_message=status.get("observacao") or "")
        if status["status"] != AUTHORIZED:
            return ConsultResult(BalanceStatus.PENDING, cpf, action_url=cache.get(_link_key(cpf)))
        try:
            value = self.client.request("clt.offer", "/marketplace/worker-payroll-loan-offers",
                                        "generate_offer_v1", {"cpf_cliente": cpf}) or {}
        except PartnerError as exc:
            if exc.code in (ErrorCode.PARTNER_UNAVAILABLE, ErrorCode.PARTNER_AUTH_ERROR):
                raise
            return ConsultResult(BalanceStatus.FAIL, cpf, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message=exc.original)
        offer = value.get("trabalhador") or {}
        installment = _dec(offer.get("valor_parcela"))
        if not installment:
            return ConsultResult(BalanceStatus.FAIL, cpf, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message=f"sem oferta: {value!r}")
        return ConsultResult(
            BalanceStatus.SUCCESS, cpf,
            # O C6 não expõe a margem: a parcela da oferta máxima é o teto que cabe nela.
            available_margin=installment,
            limits=SimulationLimits(CAPABILITIES.min_installments,
                                    int(offer.get("quantidade_parcelas") or CAPABILITIES.max_installments),
                                    None, _dec(offer.get("valor_cliente"))),
        )

    def list_fee_tables(self, provider):
        # O C6 devolve as condições (convênio/seguro) por cliente na simulação; simulate escolhe a melhor.
        return [FeeTable(TABLE_ID, "C6 (melhor condição)", None, None, is_default=True)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        body = {"cpf": request.consult_external_id, "prazo": request.installments}
        if request.installment_value is not None:
            body.update(tipo_simulacao="POR_VALOR_PARCELA", valor_parcela=float(request.installment_value))
        else:
            body.update(tipo_simulacao="POR_VALOR_SOLICITADO", valor_solicitado=float(request.disbursed_amount))
        value = self.client.request("clt.simulate", "/marketplace/worker-payroll-loan-offers/simulation",
                                    "simulate_proposal_v2", body) or {}
        conditions = [c["condicao"] for c in value.get("condicoes_credito") or [] if c.get("condicao")]
        # Condição inválida (ex.: "Convênio inválido.") vem com valores zerados.
        valid = [c for c in conditions if _dec(c.get("valor_parcela"))]
        if not valid:
            reason = "; ".join(filter(None, ((c.get("convenio") or {}).get("observacao") for c in conditions)))
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original=f"sem condição válida: {reason}")
        # ponytail: escolhe a condição que mais libera ao cliente (em geral, o seguro mais barato); deixar o
        # operador escolher o seguro se pedirem.
        best = max(valid, key=lambda c: _dec(c.get("valor_cliente")) or 0)
        due = best.get("data_primeiro_vencimento")
        return CltSimulationResult(
            external_id=best.get("id_simulacao"),
            installments=best.get("quantidade_parcelas"),
            installment_value=_dec(best.get("valor_parcela")),
            disbursed_amount=_dec(best.get("valor_cliente")),
            operation_amount=_dec(best.get("valor_bruto")),
            issue_amount=_dec(best.get("valor_principal")),
            iof=_dec(best.get("valor_iof")),
            cet=_dec(best.get("custo_total_efetivo_mensal")),
            monthly_rate=_dec(best.get("taxa_cliente_mensal")),
            first_due_date=date.fromisoformat(due) if due and not due.startswith("0001") else None,
        )

    def include_proposal(self, request: ProposalRequest) -> str:
        session, a, b = self.client.session(), request.address, request.bank_account
        value = self.client.request("clt.proposal", "/marketplace/worker-payroll-loan-offers/include",
                                    "include_proposal_v1", {
                                        "id_simulacao": request.simulation_external_id, "cpf": request.cpf,
                                        "ddd": request.phone.area_code, "numero_telefone": request.phone.number,
                                        "logradouro": a.street, "numero": a.number, "cep": a.zip_code,
                                        "bairro": a.district, "cidade": a.city, "uf": a.state,
                                        "dados_bancarios": {
                                            "tipo_conta": ACCOUNT_TYPES[b.account_type], "numero_banco": b.bank,
                                            "numero_agencia": b.branch, "digito_agencia": b.branch_digit,
                                            "numero_conta": b.account, "digito_conta": b.account_digit,
                                        },
                                        "codigo_origem_6": session["typist_code"],
                                        "numero_cpf_certificado": session["certificate_cpf"],
                                    }) or {}
        if not value.get("numero_proposta"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"inclusão sem numero_proposta: {value!r}")
        return str(value["numero_proposta"])

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # o C6 não envia webhook do CLT

    def _status(self, cpf: str) -> dict:
        return self.client.request("clt.authorization.status", "/marketplace/authorization/status",
                                   "authorization_status_v1", {"cpf": cpf}) or {}
