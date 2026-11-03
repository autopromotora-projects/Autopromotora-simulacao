"""FGTS do Unno.

Fluxo: POST /fgts/applications (cotação em várias bancarizadoras, em background) -> GET /status até o menu fechar
-> GET /applications/{id} com as ofertas. O Unno não separa saldo e simulação: o saldo é a soma das parcelas
antecipadas da oferta e simulate() escolhe uma oferta pronta do menu. Sem webhook: POLLING pela task do Celery.
"""

from datetime import date, datetime

from django.core.cache import cache

from core.correlation import get_partner_session
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.fgts import FgtsAdapter
from integrations.base.types import (
    BalanceMode, BalanceResult, BalanceStatus, FeeTable, Installment, PartnerCapabilities, SimulationRequest,
    SimulationResult, WebhookEvent,
)

from .client import dec

TABLE_ID = "unno"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"fgts"}),
    providers=(),  # as bancarizadoras vêm com a oferta; não escolhemos
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=False,
    min_installments=1,
    max_installments=10,
)
WAITING = {"QUOTING"}
# Terminais sem oferta -> código. Outro estado desconhecido sem ofertas segue pendente.
FAILED = {"NO_OFFERS": ErrorCode.CREDIT_REJECTED, "EXPIRED": ErrorCode.UNKNOWN, "REJECTED": ErrorCode.CREDIT_REJECTED,
          "CANCELLED": ErrorCode.UNKNOWN, "FAILED": ErrorCode.UNKNOWN}
# Trecho do quotes[].reason (minúsculo) -> código. Primeiro que casar vence.
# ponytail: heurística por substring; o reason é texto livre de diagnóstico.
_REASON_CODES = [
    ("autoriza", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("adesão", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("saldo", ErrorCode.INSUFFICIENT_BALANCE),
]
# A task de polling roda no Celery, sem o header da sessão: guardamos a sessão e o application_id por CPF.
STASH_TTL = 24 * 3600


def _stash_key(cpf: str) -> str:
    return f"partner:unno:fgts:{cpf}"


def _available(offers: list[dict]) -> list[dict]:
    return [o for o in offers if o.get("status") == "AVAILABLE" and o.get("net_amount") is not None]


class UnnoFgtsAdapter(FgtsAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client

    def start_balance_query(self, cpf, provider):
        if provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="O Unno não trabalha com instituição financeira.")
        user_uuid = self.client.session()["user_uuid"]
        value = self.client.request("fgts.application", "POST", "/api/v1/fgts/applications",
                                    json={"customer": {"cpf": cpf}, "user_uuid": user_uuid}) or {}
        if not value.get("application_id"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"application sem id: {value!r}")
        cache.set(_stash_key(cpf), {"application_id": value["application_id"], "session": get_partner_session()},
                  STASH_TTL)
        return BalanceResult(BalanceStatus.PENDING, cpf, provider, external_id=value["application_id"])

    def get_balance_result(self, cpf, provider):
        stash = cache.get(_stash_key(cpf))
        if stash is None:
            return BalanceResult(BalanceStatus.FAIL, cpf, provider, error_code=ErrorCode.UNKNOWN,
                                 error_message="consulta do Unno perdida (cache expirado)")
        app_id, session = stash["application_id"], stash["session"]
        status = self.client.request("fgts.status", "GET", f"/api/v1/fgts/applications/{app_id}/status",
                                     session=session) or {}
        if status.get("status") in WAITING or (status.get("quotes_pending") or 0) > 0:
            return BalanceResult(BalanceStatus.PENDING, cpf, provider, external_id=app_id)
        app = self.client.request("fgts.application.get", "GET", f"/api/v1/fgts/applications/{app_id}",
                                  session=session) or {}
        offers = _available(app.get("offers") or [])
        if not offers:
            if app.get("status") not in FAILED:
                return BalanceResult(BalanceStatus.PENDING, cpf, provider, external_id=app_id)
            reasons = "; ".join(f"{q.get('source')}: {q.get('reason')}" for q in app.get("quotes") or []
                                if q.get("reason")) or app["status"]
            lowered = reasons.lower()
            code = next((c for needle, c in _REASON_CODES if needle in lowered), FAILED[app["status"]])
            return BalanceResult(BalanceStatus.FAIL, cpf, provider, external_id=app_id, error_code=code,
                                 error_message=reasons)
        # O saldo bloqueável é o da oferta que antecipa mais (soma das parcelas de saque-aniversário).
        best = max(offers, key=lambda o: dec(o.get("total_amount")) or 0)
        installments = tuple(Installment(date.fromisoformat(i["due_date"][:10]), dec(i["amount"]))
                             for i in best.get("installments") or [])
        return BalanceResult(BalanceStatus.SUCCESS, cpf, provider, external_id=app_id,
                             amount=dec(best.get("total_amount")) or sum(i.amount for i in installments),
                             installments=installments)

    def clear_balance_cache(self, cpf, provider):
        cache.delete(_stash_key(cpf))  # a próxima consulta abre outra solicitação (quota: 100/dia por parceiro)

    def list_fee_tables(self, provider):
        # As tabelas do Unno vêm por cliente, nas ofertas. Expomos uma tabela única; simulate escolhe a oferta.
        return [FeeTable(TABLE_ID, "Unno (maior valor líquido)", None, None, is_default=True)]

    def simulate(self, request: SimulationRequest):
        # ponytail: o Unno não recalcula por valor nem parcelas; devolve a oferta pronta de maior líquido.
        if not request.balance_external_id:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Consulta de saldo do Unno sem solicitação.")
        app = self.client.request("fgts.application.get", "GET",
                                  f"/api/v1/fgts/applications/{request.balance_external_id}") or {}
        now = datetime.now().astimezone()
        offers = [o for o in _available(app.get("offers") or [])
                  if datetime.fromisoformat(o["expires_at"].replace("Z", "+00:00")) > now]
        if not offers:
            raise PartnerError(ErrorCode.INVALID_REQUEST, original=f"sem ofertas válidas ({app.get('status')})",
                               message="As ofertas do Unno expiraram. Refaça a consulta de saldo.")
        offer = max(offers, key=lambda o: dec(o["net_amount"]))
        return SimulationResult(
            external_id=offer["offer_id"],
            available_balance=dec(offer["net_amount"]),
            emission_amount=dec(offer.get("gross_amount")) or dec(offer["net_amount"]),
            iof=dec(offer.get("iof")),
            tc=dec(offer.get("tc_value")),
            cet=dec(offer.get("cet_monthly")),
            annual_cet=dec(offer.get("cet_annual")),
            monthly_rate=dec(offer.get("monthly_interest_rate")),
            total_balance=dec(offer.get("total_amount")),
            total_installments=len(offer.get("installments") or []) or None,
            bank=offer.get("source") or "",
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # sem webhook: o GET é a fonte da verdade
