"""Orquestração do Crédito Privado CLT. Fala só com o registry e os tipos normalizados; nunca com um parceiro."""

import logging
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.errors import AppError
from integrations.base import registry
from integrations.base.errors import MESSAGES, ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, ConsultRequest, ConsultResult, PartnerCapabilities, ProposalRequest,
    WebhookEvent,
)

from .models import MarginConsult, Proposal, Simulation

logger = logging.getLogger(__name__)
PRODUCT = "clt"
# Consulta pendente além disso é dada como perdida (webhook que nunca chegou) e não bloqueia uma nova.
PENDING_TTL = timedelta(minutes=15)


def _adapter(partner: str):
    return registry.get_adapter(PRODUCT, partner)


def _validate_provider(caps: PartnerCapabilities, provider: str | None) -> None:
    if caps.providers and provider not in caps.provider_slugs():
        raise AppError("Selecione uma instituição financeira válida para este parceiro.", code="INVALID_REQUEST",
                       http_status=400)
    if not caps.providers and provider:
        raise AppError("Este parceiro não trabalha com instituição financeira.", code="INVALID_REQUEST",
                       http_status=400)


# --- Consentimento e margem ------------------------------------------------------

CONSULT_FIELD_LABELS = {"name": "o nome", "gender": "o sexo", "birth_date": "a data de nascimento",
                        "email": "o e-mail", "phone": "o celular"}


def _validate_consult_fields(caps: PartnerCapabilities, request: ConsultRequest) -> None:
    missing = [label for f, label in CONSULT_FIELD_LABELS.items() if f in caps.consult_fields and not getattr(request, f)]
    if missing:
        raise AppError(f"Informe {', '.join(missing)} do cliente.", code="INVALID_REQUEST", http_status=400)


def create_consult(operator_id: int, partner: str, request: ConsultRequest) -> MarginConsult:
    adapter = _adapter(partner)
    _validate_provider(adapter.capabilities, request.provider)
    _validate_consult_fields(adapter.capabilities, request)
    key = {"operator_id": operator_id, "partner": partner, "provider": request.provider, "cpf": request.cpf}
    MarginConsult.objects.filter(**key, status=MarginConsult.Status.PENDING,
                                 created_at__lt=timezone.now() - PENDING_TTL).update(
        status=MarginConsult.Status.FAIL, error_code=ErrorCode.PARTNER_UNAVAILABLE.value,
        error_message=MESSAGES[ErrorCode.PARTNER_UNAVAILABLE],
    )
    if existing := MarginConsult.objects.filter(**key, status=MarginConsult.Status.PENDING).first():
        return existing
    try:
        with transaction.atomic():
            consult = MarginConsult.objects.create(**key)
    except IntegrityError:  # corrida: outra requisição criou a pendente ao mesmo tempo
        return MarginConsult.objects.get(**key, status=MarginConsult.Status.PENDING)
    message = ""
    try:
        result = adapter.start_consult(request)
    except PartnerError as exc:
        logger.warning("Falha ao iniciar consulta de margem %s: %s", consult.pk, exc.original)
        result = ConsultResult(BalanceStatus.FAIL, "", error_code=exc.code)
        message = exc.message  # pt-BR pronta para exibir: diz o que corrigir (ex.: validação do parceiro)
    MarginConsult.objects.filter(pk=consult.pk).update(external_id=result.external_id)
    if apply_consult_result(consult, result) and message:
        MarginConsult.objects.filter(pk=consult.pk).update(error_message=message)
    consult.refresh_from_db()
    return consult


def apply_consult_result(consult: MarginConsult, result: ConsultResult) -> bool:
    """Grava o resultado final. Só altera consultas ainda pendentes (idempotente)."""
    if result.status == BalanceStatus.PENDING:
        return False
    fields = {"status": result.status.value}
    if result.status == BalanceStatus.SUCCESS:
        limits = result.limits
        fields.update(available_margin=result.available_margin, limits=limits and {
            "installments_min": limits.installments_min, "installments_max": limits.installments_max,
            "value_min": _str(limits.value_min), "value_max": _str(limits.value_max),
        })
    else:
        code = ErrorCode(result.error_code) if result.error_code in set(ErrorCode) else ErrorCode.UNKNOWN
        fields.update(error_code=code.value, error_message=MESSAGES[code])  # original fica no IntegrationLog
    return bool(MarginConsult.objects.filter(pk=consult.pk, status=MarginConsult.Status.PENDING).update(**fields))


def refresh_consult(consult: MarginConsult) -> MarginConsult:
    """Parceiro em POLLING: consulta o estado no parceiro a cada leitura de uma consulta pendente.
    O frontend já faz polling da consulta, então não há task: cada GET avança o estado."""
    if consult.status != MarginConsult.Status.PENDING or not consult.external_id:
        return consult
    adapter = _adapter(consult.partner)
    if adapter.capabilities.balance_mode != BalanceMode.POLLING:
        return consult
    try:
        result = adapter.get_consult_result(consult.external_id)
    except PartnerError as exc:
        if exc.code == ErrorCode.PARTNER_UNAVAILABLE:  # instabilidade: tenta de novo na próxima leitura
            logger.warning("Falha ao acompanhar consulta de margem %s: %s", consult.pk, exc.original)
            return consult
        if apply_consult_result(consult, ConsultResult(BalanceStatus.FAIL, consult.external_id, error_code=exc.code)):
            MarginConsult.objects.filter(pk=consult.pk).update(error_message=exc.message)
        consult.refresh_from_db()
        return consult
    if result.status == BalanceStatus.PENDING:
        MarginConsult.objects.filter(pk=consult.pk).update(action_url=result.action_url or "")
    else:
        apply_consult_result(consult, result)
    consult.refresh_from_db()
    return consult


class ConsultNotFound(LookupError):
    pass


def handle_webhook_event(partner: str, event: WebhookEvent) -> None:
    result = event.consult
    consult = MarginConsult.objects.filter(partner=partner, external_id=result.external_id).first()
    if consult is None:
        # O webhook pode chegar antes de gravarmos o external_id devolvido pelo parceiro: levanta para o
        # process_webhook tentar de novo (backoff). Consultas feitas fora deste sistema acabam como "failed".
        raise ConsultNotFound(f"consulta {result.external_id} ainda não gravada")
    apply_consult_result(consult, result)


def _str(value):
    return None if value is None else str(value)


# --- Tabelas e simulação ------------------------------------------------------

def list_fee_tables(partner: str, provider: str | None):
    adapter = _adapter(partner)
    _validate_provider(adapter.capabilities, provider)
    return adapter.list_fee_tables(provider)


def create_simulation(consult: MarginConsult, fee_table_id: str, installments: int,
                      disbursed_amount: Decimal | None, installment_value: Decimal | None) -> Simulation:
    if consult.status != MarginConsult.Status.SUCCESS:
        raise AppError("A consulta de margem ainda não foi concluída com sucesso.", code="CONSULT_NOT_READY",
                       http_status=409)
    adapter = _adapter(consult.partner)
    table = next((t for t in adapter.list_fee_tables(consult.provider) if t.id == fee_table_id), None)
    if table is None:
        raise AppError("Tabela de juros inválida ou indisponível.", code="INVALID_REQUEST", http_status=400)
    if table.installment_options and installments not in table.installment_options:
        raise AppError("Prazo não disponível para a tabela escolhida.", code="INVALID_REQUEST", http_status=400)
    limits = consult.limits or {}
    low, high = limits.get("installments_min"), limits.get("installments_max")
    if low and high and not low <= installments <= high:
        raise AppError(f"Informe entre {low} e {high} parcelas.", code="INVALID_REQUEST", http_status=400)

    result = adapter.simulate(CltSimulationRequest(
        consult_external_id=consult.external_id, provider=consult.provider, fee_table_id=table.id,
        installments=installments, disbursed_amount=disbursed_amount, installment_value=installment_value,
    ))
    simulation = Simulation.objects.create(
        consult=consult, partner=consult.partner, provider=consult.provider, fee_table_id=table.id,
        requested_installments=installments, requested_disbursed_amount=disbursed_amount,
        requested_installment_value=installment_value,
        external_id=result.external_id or "", installments=result.installments,
        installment_value=result.installment_value, disbursed_amount=result.disbursed_amount,
        operation_amount=result.operation_amount, issue_amount=result.issue_amount, iof=result.iof, cet=result.cet,
        monthly_rate=result.monthly_rate if result.monthly_rate is not None else table.monthly_rate,
        first_due_date=result.first_due_date, bank=result.bank,
    )
    simulation.refresh_from_db()  # devolve os valores como gravados (casas decimais do banco)
    return simulation


# --- Digitação da proposta ------------------------------------------------------

def create_proposal(simulation: Simulation, request: ProposalRequest) -> Proposal:
    """`request` sem simulation_external_id/cpf: vêm da simulação e da consulta."""
    adapter = _adapter(simulation.partner)
    if not adapter.capabilities.proposal or not simulation.external_id:
        raise AppError("Este parceiro não aceita digitação de proposta pelo sistema.", code="INVALID_REQUEST",
                       http_status=400)
    # Trava a simulação durante a chamada: dois cliques não digitam duas propostas no banco.
    with transaction.atomic():
        Simulation.objects.select_for_update().filter(pk=simulation.pk).first()
        if existing := Proposal.objects.filter(simulation=simulation).first():
            raise AppError(f"Proposta já digitada: {existing.number}.", code="PROPOSAL_EXISTS", http_status=409)
        number = adapter.include_proposal(replace(request, simulation_external_id=simulation.external_id,
                                                  cpf=simulation.consult.cpf))
        return Proposal.objects.create(simulation=simulation, partner=simulation.partner, number=number)
