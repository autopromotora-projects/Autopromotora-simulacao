"""Consignado Privado (CLT) da Presença Bank.

Fluxo da Presença: gerar termo -> aceite (termo próprio) -> vínculos -> margem -> tabelas (v6) -> operação.
Tudo é síncrono, então start_consult devolve success/fail na hora.
"""

from decimal import Decimal

from django.core.cache import cache

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, SimulationLimits, WebhookEvent,
)

from .client import PresencaClient

PRODUTO_ID = 28  # fixo para o Consignado Privado
TABLE_ID = "presenca"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.SYNC,
    requires_fee_table=True,
    # VERIFICAR COM PRESENÇA: faixa geral de prazos; os prazos reais vêm das ofertas de /v6/.../disponiveis.
    min_installments=6,
    max_installments=36,
)
# A simulação da Presença precisa dos dados do tomador (nome, mãe, vínculo...), que não gravamos no banco.
# ponytail: ficam no cache por 24h com chave do autorizacaoId; depois disso é preciso refazer a consulta.
STASH_TTL = 24 * 3600


def _stash_key(external_id: str) -> str:
    return f"partner:presenca:clt:{external_id}"


def _dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


class PresencaCltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client: PresencaClient):
        self.client = client

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="A Presença não trabalha com instituição financeira.")
        phone = f"{request.phone.area_code}{request.phone.number}"
        term = self.client.request("clt.term.create", "POST", "/consultas/termo-inss", json={
            "cpf": request.cpf, "nome": request.name, "telefone": phone, "produtoId": PRODUTO_ID,
        }) or {}
        external_id = term.get("autorizacaoId") if isinstance(term, dict) else None
        if not external_id:
            raise PartnerError(ErrorCode.UNKNOWN, original=f"termo sem autorizacaoId: {term!r}")
        try:
            # Termo próprio: o cliente já aceitou na nossa tela, então registramos o aceite em nome dele.
            # VERIFICAR COM PRESENÇA: userAgent e GeoLocation não são coletados; enviamos o que temos do device.
            self.client.request("clt.term.sign", "PUT", f"/consultas/termo-inss/{external_id}",
                                headers={"tenant-id": self.client.config.tenant_id}, json={
                                    "userAgent": f"{request.device.name} ({request.device.os}; {request.device.model})",
                                    "OperationalSystem": request.device.os, "DeviceModel": request.device.model,
                                    "DeviceName": request.device.name, "DeviceType": request.device.type,
                                })
            links = self.client.request("clt.links", "POST", "/v3/operacoes/consignado-privado/consultar-vinculos",
                                        json={"cpf": request.cpf}) or {}
            # ponytail: usa o primeiro vínculo ativo; permitir escolher o vínculo se aparecerem clientes com vários.
            link = next((v for v in links.get("id") or [] if v.get("elegivel")), None)
            if link is None:
                return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                     error_message="nenhum vínculo empregatício ativo")
            margin = self.client.request("clt.margin", "POST", "/v3/operacoes/consignado-privado/consultar-margem",
                                         json={"cpf": request.cpf, "matricula": link["matricula"],
                                               "cnpj": link["numeroInscricaoEmpregador"]}) or {}
        except PartnerError as exc:
            if exc.code in (ErrorCode.PARTNER_UNAVAILABLE, ErrorCode.PARTNER_AUTH_ERROR):
                raise
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=exc.code, error_message=exc.original)

        available = _dec(margin.get("valorMargemDisponivel"))
        cache.set(_stash_key(external_id), {
            "margem": str(available or 0),
            "tomador": {
                "telefone": {"ddd": request.phone.area_code, "numero": request.phone.number},
                "cpf": request.cpf,
                "nome": request.name,
                "dataNascimento": margin.get("dataNascimento") or request.birth_date.isoformat(),
                "nomeMae": margin.get("nomeMae") or "",
                "email": request.email,
                "sexo": margin.get("sexo") or ("F" if request.gender == "female" else "M"),
                "vinculoEmpregaticio": {
                    "cnpjEmpregador": margin.get("cnpjEmpregador") or link["numeroInscricaoEmpregador"],
                    "registroEmpregaticio": margin.get("registroEmpregaticio") or link["matricula"],
                },
                "dadosBancarios": {"codigoBanco": None, "agencia": None, "conta": None, "digitoConta": None,
                                   "formaCredito": None},
                # A API rejeita null aqui: subcampos vazios.
                "endereco": {k: "" for k in ("cep", "rua", "numero", "complemento", "cidade", "estado", "bairro")},
            },
        }, STASH_TTL)
        if not available or available <= 0:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message="sem margem disponível")
        return ConsultResult(
            BalanceStatus.SUCCESS, external_id, available_margin=available,
            limits=SimulationLimits(CAPABILITIES.min_installments, CAPABILITIES.max_installments, None, None),
        )

    def list_fee_tables(self, provider):
        # A Presença não tem catálogo de tabelas: as ofertas vêm por cliente na simulação.
        # Expomos uma tabela única; simulate escolhe a melhor oferta do prazo pedido.
        return [FeeTable(TABLE_ID, "Presença (melhor oferta do prazo)", None, None, is_default=True)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        stash = cache.get(_stash_key(request.consult_external_id))
        if stash is None:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Consulta de margem expirada. Refaça a consulta.")
        margin = Decimal(stash["margem"])
        target_installment = request.installment_value or margin
        if target_installment > margin:
            raise PartnerError(ErrorCode.CREDIT_REJECTED, message="Valor da parcela acima da margem disponível.")
        offers = self.client.request("clt.simulate", "POST", "/v6/operacoes/simulacao/disponiveis", json={
            "tomador": stash["tomador"],
            "proposta": {"valorSolicitado": 0, "quantidadeParcelas": 0, "produtoId": PRODUTO_ID,
                         "valorParcela": float(target_installment)},
            "documentos": [],
        }) or []
        offers = [o for o in offers if o.get("prazo") == request.installments]
        if not offers:
            raise PartnerError(ErrorCode.CREDIT_REJECTED, message="Prazo não disponível para este cliente.")
        offer = max(offers, key=lambda o: _dec(o.get("valorLiberado")) or 0)
        installment, disbursed = _dec(offer.get("valorParcela")), _dec(offer.get("valorLiberado"))
        if request.disbursed_amount is not None:
            if request.disbursed_amount > disbursed:
                raise PartnerError(ErrorCode.CREDIT_REJECTED,
                                   message=f"Valor máximo liberado em {request.installments}x: R$ {disbursed}.")
            # ponytail: a Presença só simula por parcela; escala linear (PMT é proporcional ao principal com taxa
            # e prazo fixos). Diferença de centavos pelo IOF; trocar se a Presença aceitar valorSolicitado.
            installment = (installment * request.disbursed_amount / disbursed).quantize(Decimal("0.01"))
            disbursed = request.disbursed_amount
        return CltSimulationResult(
            external_id=str(offer.get("id")),  # tabelaId, usado depois em POST /v3/operacoes
            installments=offer.get("prazo"),
            installment_value=installment,
            disbursed_amount=disbursed,
            operation_amount=None, issue_amount=None, iof=None, cet=None,
            # VERIFICAR COM PRESENÇA: taxaJuros assumida em % a.m. (4.52 = 4,52%).
            monthly_rate=_dec(offer.get("taxaJuros")),
            first_due_date=None,
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # consulta síncrona: nada chega por webhook
