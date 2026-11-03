"""Crédito Privado CLT do Unno.

Fluxo: POST /clt/applications -> o trabalhador assina o termo em authorization.consent_url -> o Unno consulta a
margem na Dataprev -> POST /simulations sobre um vínculo (202) -> GET até o menu fechar. Sem webhook: o estado
da consulta avança em get_consult_result, chamado a cada leitura (POLLING); simulate() espera o menu na própria
requisição, com prazo curto (o gunicorn derruba o worker em 30 s).
"""

import time
from datetime import date

import environ
from django.core.cache import cache

from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable,
    PartnerCapabilities, SimulationLimits, WebhookEvent,
)

from .client import dec

env = environ.Env()
TABLE_ID = "unno"
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),
    balance_mode=BalanceMode.POLLING,
    requires_fee_table=True,
    min_installments=1,
    max_installments=48,
)
# VERIFICAR COM UNNO: o prazo é definido pela bancarizadora na simulação; não há faixa antes dela.
LIMITS = SimulationLimits(CAPABILITIES.min_installments, CAPABILITIES.max_installments, None, None)
PENDING = {"AWAITING_AUTHORIZATION", "MARGIN_QUERY"}  # e qualquer estado desconhecido sem vínculos
FAILED = {
    "AUTHORIZATION_UNAVAILABLE": ErrorCode.CLIENT_NOT_AUTHORIZED,
    "NO_MARGIN": ErrorCode.CREDIT_REJECTED,
    "REJECTED": ErrorCode.CREDIT_REJECTED,
    "EXPIRED": ErrorCode.UNKNOWN,
    "CANCELLED": ErrorCode.UNKNOWN,
    "FAILED": ErrorCode.UNKNOWN,
}
POLL_INTERVAL = 2.0
# Cada POST /simulations recota em todas as bancarizadoras e o Unno limita a frequência por operador:
# o menu de um mesmo valor é reaproveitado ao trocar só o prazo. As ofertas valem 1 h.
MENU_TTL = 30 * 60


def _menu_key(app_id: str, basis: str, amount) -> str:
    return f"partner:unno:clt:menu:{app_id}:{basis}:{amount}"


def _employment(app: dict) -> dict | None:
    # ponytail: usa o vínculo elegível de maior margem (a lista vem ordenada); permitir escolher se aparecerem
    # clientes com vários vínculos.
    return next((e for e in app.get("employments") or [] if e.get("eligibility") != "INELIGIBLE"
                 and (dec(e.get("available_margin")) or 0) > 0), None)


class UnnoCltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client):
        self.client = client
        self.wait_seconds = env.float("UNNO_SIMULATION_WAIT_SECONDS", default=20.0)

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        if request.provider:
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="O Unno não trabalha com instituição financeira.")
        value = self.client.request("clt.application", "POST", "/api/v1/clt/applications", json={
            "customer": {
                "cpf": request.cpf, "phone": f"{request.phone.area_code}{request.phone.number}",
                "email": request.email, "name": request.name, "birth_date": request.birth_date.isoformat(),
                "gender": "FEMALE" if request.gender == "female" else "MALE",
            },
            "user_uuid": self.client.session()["user_uuid"],
        }) or {}
        if not value.get("application_id"):
            raise PartnerError(ErrorCode.UNKNOWN, original=f"application sem id: {value!r}")
        return ConsultResult(BalanceStatus.PENDING, value["application_id"],
                             action_url=(value.get("authorization") or {}).get("consent_url"))

    def get_consult_result(self, external_id: str) -> ConsultResult:
        app = self._application(external_id)
        status = app.get("status")
        if status in FAILED:
            detail = app.get("margin_failure_reason") or (app.get("authorization") or {}).get("reason") or status
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=FAILED[status], error_message=detail)
        if status in PENDING or not app.get("employments"):
            url = (app.get("authorization") or {}).get("consent_url") if status == "AWAITING_AUTHORIZATION" else None
            return ConsultResult(BalanceStatus.PENDING, external_id, action_url=url)
        employment = _employment(app)
        if employment is None:
            return ConsultResult(BalanceStatus.FAIL, external_id, error_code=ErrorCode.CREDIT_REJECTED,
                                 error_message="nenhum vínculo elegível com margem")
        return ConsultResult(BalanceStatus.SUCCESS, external_id,
                             available_margin=dec(employment["available_margin"]), limits=LIMITS)

    def list_fee_tables(self, provider):
        # As tabelas do Unno vêm por cliente no menu (uma oferta por tabela e prazo).
        # Expomos uma tabela única; simulate escolhe a melhor oferta do prazo pedido.
        return [FeeTable(TABLE_ID, "Unno (melhor oferta do prazo)", None, None, is_default=True)]

    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult:
        app_id = request.consult_external_id
        if request.installment_value is not None:
            basis, field, amount = "INSTALLMENT", "installment_amount", request.installment_value
        else:
            basis, field, amount = "NET_AMOUNT", "net_amount", request.disbursed_amount
        offers = cache.get(_menu_key(app_id, basis, amount))
        if offers is None:
            employment = _employment(self._application(app_id))
            if employment is None:
                raise PartnerError(ErrorCode.CREDIT_REJECTED, message="Nenhum vínculo elegível com margem no Unno.")
            self.client.request("clt.simulate", "POST", f"/api/v1/clt/applications/{app_id}/simulations", json={
                "employment_id": employment["employment_id"], "basis": basis, field: float(amount),
            })
            offers = self._wait_menu(app_id)
            cache.set(_menu_key(app_id, basis, amount), offers, MENU_TTL)
        # O menu vem ordenado por net_amount decrescente: o primeiro do prazo é o que mais entrega.
        offer = next((o for o in offers if o.get("installment_count") == request.installments), None)
        if offer is None:
            prazos = ", ".join(str(n) for n in sorted({o.get("installment_count") for o in offers}))
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original=f"prazo {request.installments} fora do menu",
                               message=f"Prazo não disponível no Unno. Prazos ofertados: {prazos}.")
        due = offer.get("first_due_date")
        return CltSimulationResult(
            external_id=offer["offer_id"],
            installments=offer["installment_count"],
            installment_value=dec(offer.get("installment_amount")),
            disbursed_amount=dec(offer.get("net_amount")),
            operation_amount=dec(offer.get("total_amount")),
            issue_amount=None,
            iof=dec(offer.get("iof")),
            cet=dec(offer.get("cet_monthly")),
            monthly_rate=dec(offer.get("monthly_interest_rate")),
            first_due_date=date.fromisoformat(due[:10]) if due else None,
            bank=offer.get("source") or "",
        )

    def parse_webhook(self, event, payload):
        return WebhookEvent()  # sem webhook: o GET é a fonte da verdade

    def _application(self, app_id: str) -> dict:
        return self.client.request("clt.application.get", "GET", f"/api/v1/clt/applications/{app_id}") or {}

    def _wait_menu(self, app_id: str) -> list[dict]:
        """Espera o menu fechar (quotes_pending == 0) até wait_seconds; no prazo, usa o que já chegou."""
        deadline = time.monotonic() + self.wait_seconds
        while True:
            status = self.client.request("clt.status", "GET", f"/api/v1/clt/applications/{app_id}/status") or {}
            settled = status.get("status") != "QUOTING" and not status.get("quotes_pending")
            if settled or time.monotonic() >= deadline:
                break
            time.sleep(POLL_INTERVAL)
        app = self._application(app_id)
        offers = [o for o in app.get("offers") or []
                  if o.get("status") == "AVAILABLE" and o.get("installment_count")]
        if not offers:
            reasons = "; ".join(f"{q.get('source')}: {q.get('reason')}" for q in app.get("quotes") or []
                                if q.get("reason"))
            if not settled:
                raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original=f"menu não fechou em {self.wait_seconds}s")
            raise PartnerError(ErrorCode.CREDIT_REJECTED, original=reasons or str(app.get("status")),
                               message="Nenhuma bancarizadora do Unno ofertou para este valor.")
        return offers
