"""Crédito Privado CLT da Hub de Crédito.

Fluxo da Hub: POST /presimulacao -> a Hub consulta a DataPrev em segundo plano (o cliente pode precisar aceitar
o termo em termo.hubcredito.com.br) -> GET /presimulacao/{id} até virar SimulacoesDisponiveis -> POST /Clt/simular.
A Hub não tem webhook: o estado avança em get_consult_result, chamado a cada leitura da consulta (POLLING).
"""

import re
from datetime import date
from decimal import Decimal

from django.core.cache import cache

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, SimulationLimits, WebhookEvent,
)

TIPO_OPERACAO = "27"  # CLT
TABLE_ID = "hubcredito"
TERM_URL = "https://termo.hubcredito.com.br/"
# VERIFICAR COM HUB: numeroParcelas é obrigatório na pré-simulação, mas a simulação devolve a melhor oferta de
# cada tabela de qualquer forma; o prazo real é escolhido depois, em simulate().
PRESIM_INSTALLMENTS = 12
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=True,
    min_installments=1,
    max_installments=48,
)
# Status da pré-simulação (idStatus) -> resultado. Não listado: segue pendente
# (0 Pendente, 1 EmProcessamento, 4 SelecionandoVinculo, 11 AguardandoAssinaturaTermo, 13 AguardandoRetornoBancarizador).
READY = {3, 6, 12}  # EscolherVinculo, SimulacoesDisponiveis, Concluida
AWAITING_TERM = 11
FAILED = {
    2: ErrorCode.CREDIT_REJECTED,      # NaoElegivel
    5: ErrorCode.CREDIT_REJECTED,      # SemOpcoes
    7: ErrorCode.UNKNOWN,              # Erro
    8: ErrorCode.UNKNOWN,              # Cancelada
    9: ErrorCode.CREDIT_REJECTED,      # NaoEncontradoDataPrev
    10: ErrorCode.PARTNER_UNAVAILABLE,  # TipoOperacaoInativo
    14: ErrorCode.CREDIT_REJECTED,     # EmpresaEmSituacaoIrregular
    15: ErrorCode.INVALID_REQUEST,     # DadosClienteInvalidos
}
# simulate() precisa do CPF, da loja e do vínculo, que não gravamos no banco.
# ponytail: ficam no cache por 24h com chave do id da pré-simulação; depois disso é preciso refazer a consulta.
STASH_TTL = 24 * 3600


def _stash_key(external_id: str) -> str:
    return f"partner:hubcredito:clt:{external_id}"


def _dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


class HubCreditoCltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="A Hub de Crédito não trabalha com instituição financeira.")
        loja_id = self.client.session()["loja_id"]
        value = self.client.request("clt.presimulation", "POST", "/presimulacao", json={
            "cpf": request.cpf, "lojaId": loja_id, "numeroParcelas": PRESIM_INSTALLMENTS, "valor": 0,
            "tipoOperacao": TIPO_OPERACAO, "nome": request.name, "email": request.email,
            "telefone": f"{request.phone.area_code}{request.phone.number}",
            "dataNascimento": f"{request.birth_date.isoformat()}T00:00:00.000Z",
            "sexo": "Feminino" if request.gender == "female" else "Masculino",
            "cidade": "",  # VERIFICAR COM HUB: obrigatório na doc, mas não coletamos a cidade no formulário
        }) or {}
        if not value.get("id"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"pré-simulação sem id: {value!r}")
        external_id = str(value["id"])
        cache.set(_stash_key(external_id), {"cpf": request.cpf, "loja_id": loja_id}, STASH_TTL)
        return ConsultResult(BalanceStatus.PENDING, external_id)

    def get_consult_result(self, external_id: str) -> ConsultResult:
        stash = self._stash(external_id)
        value = self.client.request("clt.presimulation.get", "GET", f"/presimulacao/{external_id}") or {}
        status = value.get("idStatus")
        if status in FAILED:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=FAILED[status],
                                 error_message=value.get("mensagemErro") or value.get("statusDescricao") or "")
        if status not in READY:
            url = (value.get("linkAssinaturaExterno") or TERM_URL) if status == AWAITING_TERM else None
            return ConsultResult(BalanceStatus.PENDING, external_id, action_url=url)

        # ponytail: usa o primeiro vínculo elegível; permitir escolher o vínculo se aparecerem clientes com vários.
        link = next((v for v in value.get("vinculos") or [] if v.get("elegivel")), None)
        if value.get("requerVinculo") and link is None:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message="nenhum vínculo elegível")
        stash["link"] = link if value.get("requerVinculo") else None
        cache.set(_stash_key(external_id), stash, STASH_TTL)
        try:
            offers = self._offers(external_id, stash, PRESIM_INSTALLMENTS, Decimal(0))
        except PartnerError as exc:
            if exc.code in (ErrorCode.PARTNER_UNAVAILABLE, ErrorCode.PARTNER_AUTH_ERROR):
                raise
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=exc.code, error_message=exc.original)
        prazos = [o["numeroParcelas"] for o in offers]
        return ConsultResult(
            BalanceStatus.SUCCESS, external_id,
            # A Hub não expõe a margem: a maior parcela ofertada é o teto que cabe na margem do cliente.
            available_margin=max(_dec(o["valorParcela"]) for o in offers),
            limits=SimulationLimits(min(prazos), max(prazos), None,
                                    max(_dec(o["valorDesembolsoTrabalhador"]) for o in offers)),
        )

    def list_fee_tables(self, provider):
        # As tabelas da Hub vêm por cliente na simulação (uma oferta por tabela/prazo).
        # Expomos uma tabela única; simulate escolhe a oferta do prazo pedido.
        return [FeeTable(TABLE_ID, "Hub de Crédito (melhor oferta do prazo)", None, None, is_default=True)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        stash = self._stash(request.consult_external_id)
        offers = self._offers(request.consult_external_id, stash, request.installments,
                              request.disbursed_amount or Decimal(0))
        offer = next((o for o in offers if o["numeroParcelas"] == request.installments), None)
        if offer is None:
            prazos = ", ".join(str(o["numeroParcelas"]) for o in offers)
            raise PartnerError(ErrorCode.CREDIT_REJECTED, message=f"Prazo não disponível. Prazos ofertados: {prazos}.")
        installment, disbursed = _dec(offer["valorParcela"]), _dec(offer["valorDesembolsoTrabalhador"])
        if request.installment_value is not None:
            if request.installment_value > installment:
                raise PartnerError(ErrorCode.CREDIT_REJECTED,
                                   message=f"Parcela máxima em {request.installments}x: R$ {installment}.")
            # ponytail: a Hub só simula por valor; escala linear (PMT proporcional ao principal com taxa e prazo
            # fixos). Diferença de centavos pelo seguro/IOF.
            disbursed = (disbursed * request.installment_value / installment).quantize(Decimal("0.01"))
            installment = request.installment_value
        due = offer.get("dataDeVencimento")
        return CltSimulationResult(
            external_id=offer.get("idProposta"),
            installments=offer["numeroParcelas"],
            installment_value=installment,
            disbursed_amount=disbursed,
            operation_amount=_dec(offer.get("valorDesembolsoTotal")),
            issue_amount=None,
            iof=None,
            # VERIFICAR COM HUB: cet vem 0 nos exemplos; taxaJuros assumida em % a.m. (5.71 = 5,71%).
            cet=_dec(offer.get("cet")) or None,
            monthly_rate=_dec(offer.get("taxaJuros")),
            first_due_date=date.fromisoformat(due[:10]) if due else None,
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # a Hub não envia webhook do CLT

    def _stash(self, external_id: str) -> dict:
        stash = cache.get(_stash_key(external_id))
        if stash is None:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Consulta de margem expirada. Refaça a consulta.")
        return stash

    def _offers(self, external_id: str, stash: dict, installments: int, amount: Decimal) -> list[dict]:
        link = stash.get("link") or {}
        value = self.client.request("clt.simulate", "POST", "/Clt/simular", json={
            "cpf": stash["cpf"], "lojaId": stash["loja_id"], "numeroParcelas": installments, "valor": float(amount),
            "idCotacao": link.get("vinculoId"), "matricula": link.get("matricula"),
            "codigoInscricaoEmpregador": link.get("tipoInscricao"),
            "numeroInscricaoEmpregador": re.sub(r"\D", "", link.get("numeroInscricao") or "") or None,
            "PreSimulacaoId": int(external_id),
        })
        offers = [{**o["opcaoProposta"], "tabela": o.get("tabelaFinanciamento")}
                  for o in value or [] if o.get("opcaoProposta")]
        if not offers:  # a Hub devolve "errors" com hasError=false quando não há oferta
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original="sem ofertas na simulação")
        return offers
