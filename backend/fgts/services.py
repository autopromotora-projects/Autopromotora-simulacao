"""Orquestração do FGTS. Fala só com o registry e os tipos normalizados; nunca com um parceiro."""

import logging
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction

from core.correlation import get_partner_session
from core.errors import AppError
from integrations.base import registry
from integrations.base.errors import MESSAGES, ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceResult, BalanceStatus, Installment, PartnerCapabilities, SimulationRequest, WebhookEvent,
)

from .models import BalanceQuery, Simulation

logger = logging.getLogger(__name__)
PRODUCT = "fgts"


def _adapter(partner: str):
    return registry.get_adapter(PRODUCT, partner)


def _validate_provider(caps: PartnerCapabilities, provider: str | None) -> None:
    if caps.providers and provider not in caps.provider_slugs():
        raise AppError("Selecione uma instituição financeira válida para este parceiro.", code="INVALID_REQUEST",
                       http_status=400)
    if not caps.providers and provider:
        raise AppError("Este parceiro não trabalha com instituição financeira.", code="INVALID_REQUEST",
                       http_status=400)


# --- Saldo -------------------------------------------------------------------

def create_balance_query(partner: str, provider: str | None, cpf: str) -> BalanceQuery:
    adapter = _adapter(partner)
    _validate_provider(adapter.capabilities, provider)
    key = {"partner": partner, "provider": provider, "cpf": cpf}
    if existing := BalanceQuery.objects.filter(**key, status=BalanceQuery.Status.PENDING).first():
        return existing
    try:
        with transaction.atomic():
            query = BalanceQuery.objects.create(**key)
    except IntegrityError:  # corrida: outra requisição criou a pendente ao mesmo tempo
        return BalanceQuery.objects.get(**key, status=BalanceQuery.Status.PENDING)
    _start(query, adapter)
    return query


def refresh_balance_query(query: BalanceQuery) -> BalanceQuery:
    """Limpa o cache do parceiro e refaz a consulta no mesmo registro."""
    adapter = _adapter(query.partner)
    adapter.clear_balance_cache(query.cpf, query.provider)
    try:
        with transaction.atomic():
            BalanceQuery.objects.filter(pk=query.pk).update(
                status=BalanceQuery.Status.PENDING, external_id="", amount=None, installments=[],
                error_code="", error_message="",
            )
    except IntegrityError:  # já existe outra consulta pendente para o mesmo CPF
        return BalanceQuery.objects.get(partner=query.partner, provider=query.provider, cpf=query.cpf,
                                        status=BalanceQuery.Status.PENDING)
    query.refresh_from_db()
    _start(query, adapter)
    return query


def _start(query: BalanceQuery, adapter) -> None:
    try:
        result = adapter.start_balance_query(query.cpf, query.provider)
    except PartnerError as exc:
        logger.warning("Falha ao iniciar consulta %s: %s", query.pk, exc.original)
        result = BalanceResult(BalanceStatus.FAIL, query.cpf, query.provider, error_code=exc.code)
    apply_balance_result(query, result)
    if result.status == BalanceStatus.PENDING and adapter.capabilities.balance_mode == BalanceMode.POLLING:
        from .tasks import poll_balance_query

        poll_balance_query.apply_async(args=[str(query.pk), 1, get_partner_session()], countdown=polling_delay(0))
    query.refresh_from_db()


def polling_delay(attempt: int) -> int:
    return min(settings.BALANCE_POLLING_BASE_DELAY_SECONDS * 2 ** attempt, settings.BALANCE_POLLING_MAX_DELAY_SECONDS)


def apply_balance_result(query: BalanceQuery, result: BalanceResult) -> bool:
    """Grava o resultado final. Só altera consultas ainda pendentes (idempotente)."""
    if result.status == BalanceStatus.PENDING:
        return False
    fields = {"status": result.status.value, "external_id": result.external_id or ""}
    if result.status == BalanceStatus.SUCCESS:
        fields.update(amount=result.amount, installments=[
            {"due_date": i.due_date.isoformat(), "amount": str(i.amount)} for i in result.installments
        ])
    else:
        code = ErrorCode(result.error_code) if result.error_code in set(ErrorCode) else ErrorCode.UNKNOWN
        fields.update(error_code=code.value, error_message=MESSAGES[code])  # original fica no IntegrationLog
    return bool(BalanceQuery.objects.filter(pk=query.pk, status=BalanceQuery.Status.PENDING).update(**fields))


def handle_webhook_event(partner: str, event: WebhookEvent) -> None:
    result = event.balance
    query = (BalanceQuery.objects
             .filter(partner=partner, cpf=result.cpf, provider=result.provider, status=BalanceQuery.Status.PENDING)
             .order_by("-created_at").first())
    if query is None:
        logger.info("Webhook de saldo sem consulta pendente (%s/%s %s) — ignorado", partner, result.provider, result.cpf)
        return
    apply_balance_result(query, result)


# --- Tabelas e simulação ------------------------------------------------------

def list_fee_tables(partner: str, provider: str | None):
    adapter = _adapter(partner)
    _validate_provider(adapter.capabilities, provider)
    return adapter.list_fee_tables(provider)


def create_simulation(balance_query: BalanceQuery, fee_table_id: str | None, target_amount: Decimal,
                      installments: list[Installment]) -> Simulation:
    if balance_query.status != BalanceQuery.Status.SUCCESS:
        raise AppError("A consulta de saldo ainda não foi concluída com sucesso.", code="BALANCE_QUERY_NOT_READY",
                       http_status=409)
    adapter = _adapter(balance_query.partner)
    caps = adapter.capabilities
    if not caps.min_installments <= len(installments) <= caps.max_installments:
        raise AppError(f"Informe entre {caps.min_installments} e {caps.max_installments} parcelas.",
                       code="INVALID_REQUEST", http_status=400)

    table = None
    if caps.requires_fee_table or fee_table_id:
        tables = adapter.list_fee_tables(balance_query.provider)
        if fee_table_id:
            table = next((t for t in tables if t.id == fee_table_id), None)
        else:
            table = next((t for t in tables if t.is_default), tables[0] if tables else None)
        if table is None:
            raise AppError("Tabela de juros inválida ou indisponível.", code="INVALID_REQUEST", http_status=400)

    result = adapter.simulate(SimulationRequest(
        cpf=balance_query.cpf, provider=balance_query.provider, balance_external_id=balance_query.external_id or None,
        fee_table_id=table.id if table else None, target_amount=target_amount, installments=tuple(installments),
    ))
    simulation = Simulation.objects.create(
        balance_query=balance_query, partner=balance_query.partner, provider=balance_query.provider,
        fee_table_id=table.id if table else "", target_amount=target_amount,
        installments=[{"due_date": i.due_date.isoformat(), "amount": str(i.amount)} for i in installments],
        external_id=result.external_id or "",
        available_balance=result.available_balance, emission_amount=result.emission_amount, iof=result.iof,
        tc=result.tc, cet=result.cet, annual_cet=result.annual_cet,
        monthly_rate=result.monthly_rate if result.monthly_rate is not None else (table.monthly_rate if table else None),
        total_balance=result.total_balance, total_installments=result.total_installments, bank=result.bank,
    )
    simulation.refresh_from_db()  # devolve os valores como gravados (casas decimais do banco)
    return simulation
