"""Conversão V8 <-> tipos normalizados. Toda a "sujeira" da V8 fica aqui."""

from datetime import date
from decimal import Decimal

from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceResult, BalanceStatus, CltSimulationResult, ConsultResult, FeeTable, Installment, SimulationLimits,
    SimulationResult,
)

# Trecho da mensagem da V8 (minúsculo) -> código normalizado. Primeiro que casar vence.
# ponytail: heurística por substring; trocar por códigos estruturados se a V8 passar a enviá-los.
_MESSAGE_CODES = [
    ("não possui autorização", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("nao possui autorizacao", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("não autorizad", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("adesão", ErrorCode.CLIENT_NOT_AUTHORIZED),
    ("saldo insuficiente", ErrorCode.INSUFFICIENT_BALANCE),
    ("sem saldo", ErrorCode.INSUFFICIENT_BALANCE),
    ("não possui saldo", ErrorCode.INSUFFICIENT_BALANCE),
    ("não há saldo", ErrorCode.INSUFFICIENT_BALANCE),
    ("valor mínimo", ErrorCode.INSUFFICIENT_BALANCE),
]


def code_from_message(message: str | None, default: ErrorCode = ErrorCode.UNKNOWN) -> ErrorCode:
    lowered = (message or "").lower()
    return next((code for needle, code in _MESSAGE_CODES if needle in lowered), default)


def error_message_of(body) -> str:
    if isinstance(body, dict):
        for key in ("message", "errorMessage", "error_description", "error", "detail"):
            if body.get(key):
                value = body[key]
                return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    return str(body or "")


def error_from_response(status: int, body) -> PartnerError:
    original = error_message_of(body)
    if status in (401, 403):
        code = ErrorCode.PARTNER_AUTH_ERROR
    elif status >= 500 or status == 429:
        code = ErrorCode.PARTNER_UNAVAILABLE
    elif 400 <= status < 500:
        code = code_from_message(original, ErrorCode.INVALID_REQUEST)
    else:
        code = ErrorCode.UNKNOWN
    return PartnerError(code, original=f"HTTP {status}: {original}")


# VERIFICAR COM V8: a doc de saldo usa "BMS"/"GIROTECH" (maiúsculas); a de simulação e os
# webhooks usam "bms"/"qi"/"cartos" (minúsculas). Controlado por V8_PROVIDER_UPPERCASE.
def provider_out(slug: str, uppercase: bool) -> str:
    return slug.upper() if uppercase else slug.lower()


def provider_in(value: str | None) -> str | None:
    return value.lower() if value else None


def dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


def percent_from_fraction(value) -> Decimal | None:
    v = dec(value)
    return None if v is None else v * 100


def installments(items) -> tuple[Installment, ...]:
    return tuple(
        Installment(date.fromisoformat(str(i["dueDate"])[:10]), dec(i["amount"]).quantize(Decimal("0.01")))
        for i in items or []
    )


def balance_from_webhook(payload: dict) -> BalanceResult:
    cpf = str(payload.get("documentNumber") or "")
    provider = provider_in(payload.get("provider"))
    if payload.get("type") == "balance.status.received.fail":
        message = payload.get("errorMessage") or ""
        return BalanceResult(
            BalanceStatus.FAIL, cpf, provider,
            error_code=code_from_message(message), error_message=message,
        )
    # VERIFICAR COM V8: exemplos antigos do webhook não trazem balanceId/installments.
    return BalanceResult(
        BalanceStatus.SUCCESS, cpf, provider,
        external_id=payload.get("balanceId"),
        amount=dec(payload.get("balance")),
        installments=installments(payload.get("installments")),
    )


_LISTING_STATUS = {"success": BalanceStatus.SUCCESS, "fail": BalanceStatus.FAIL, "error": BalanceStatus.FAIL}


def balance_from_listing(item: dict | None, cpf: str, provider: str | None) -> BalanceResult:
    if not item:
        return BalanceResult(BalanceStatus.PENDING, cpf, provider)
    status = _LISTING_STATUS.get(str(item.get("status", "")).lower(), BalanceStatus.PENDING)
    if status == BalanceStatus.FAIL:
        message = error_message_of(item.get("statusInfo")) or str(item.get("statusInfo") or "")
        return BalanceResult(status, cpf, provider, external_id=item.get("id"),
                             error_code=code_from_message(message), error_message=message)
    return BalanceResult(
        status, cpf, provider,
        external_id=item.get("id"),
        amount=dec(item.get("amount")),
        installments=installments(item.get("periods")),
    )


def fee_table(item: dict) -> FeeTable:
    fees = item["simulation_fees"]
    return FeeTable(
        id=fees["id_simulation_fees"],
        label=fees.get("label") or "",
        # VERIFICAR COM V8: monthly_interest_rates vem em % (1.8) e annual_interest_fees em fração (0.2387).
        monthly_rate=dec(fees.get("monthly_interest_rates")),
        annual_rate=percent_from_fraction(fees.get("annual_interest_fees")),
        is_default=bool(item.get("default")),
    )


def simulation(data: dict) -> SimulationResult:
    return SimulationResult(
        external_id=data.get("id"),
        available_balance=dec(data.get("availableBalance")),
        emission_amount=dec(data.get("emissionAmount")),
        iof=dec(data.get("iof")),
        tc=dec(data.get("tc")),
        # VERIFICAR COM V8: cet/annualCet parecem frações (0.04 / 0.54) e "tax" a taxa mensal em % (1.8).
        cet=percent_from_fraction(data.get("cet")),
        annual_cet=percent_from_fraction(data.get("annualCet")),
        monthly_rate=dec(data.get("tax")),
        total_balance=dec(data.get("totalBalance")),
        total_installments=data.get("totalInstallments"),
    )


# --- Crédito Privado CLT -----------------------------------------------------

_CONSULT_FINAL = {"SUCCESS": BalanceStatus.SUCCESS, "FAILED": BalanceStatus.FAIL, "REJECTED": BalanceStatus.FAIL}


def consult_from_webhook(payload: dict) -> ConsultResult:
    """private.consignment.consult.updated. Status intermediários (WAITING_*, CONSENT_APPROVED) = pending."""
    external_id = str(payload.get("consultId") or "")
    v8_status = str(payload.get("status") or "").upper()
    status = _CONSULT_FINAL.get(v8_status, BalanceStatus.PENDING)
    if status == BalanceStatus.FAIL:
        message = str(payload.get("description") or "")
        code = ErrorCode.CREDIT_REJECTED if v8_status == "REJECTED" else code_from_message(message)
        return ConsultResult(status, external_id, error_code=code, error_message=message or v8_status)
    if status == BalanceStatus.PENDING:
        return ConsultResult(status, external_id)
    limit = payload.get("simulationLimit") or {}
    return ConsultResult(
        status, external_id,
        available_margin=dec(payload.get("availableMarginValue")),
        limits=SimulationLimits(
            installments_min=int(limit.get("installmentsMin") or 1),
            installments_max=int(limit.get("installmentsMax") or 1),
            value_min=dec(limit.get("valueMin")),
            value_max=dec(limit.get("valueMax")),
        ) if limit else None,
    )


def clt_fee_table(item: dict) -> FeeTable:
    return FeeTable(
        id=item["id"],
        label=item.get("slug") or "",
        # VERIFICAR COM V8: monthly_interest_rate (string) assumido em % (ex.: "1.8"), como no FGTS.
        monthly_rate=dec(item.get("monthly_interest_rate")),
        annual_rate=None,
        installment_options=tuple(sorted(int(n) for n in item.get("number_of_installments") or [])),
    )


def clt_simulation(data: dict) -> CltSimulationResult:
    option = data.get("disbursement_option") or {}
    first_due = option.get("first_due_date") or data.get("first_installment_date")
    return CltSimulationResult(
        external_id=data.get("id_simulation"),
        installments=data.get("number_of_installments"),
        installment_value=dec(data.get("installment_value")),
        # VERIFICAR COM V8 (FAQ 7): líquido ao cliente é disbursed_issue_amount ou final_disbursement_amount?
        disbursed_amount=dec(data.get("disbursed_issue_amount") or option.get("final_disbursement_amount")),
        operation_amount=dec(data.get("operation_amount")),
        issue_amount=dec(data.get("issue_amount")),
        iof=dec(option.get("iof_amount")),
        # VERIFICAR COM V8: cet e monthly_interest_rate assumidos em % (1.8 = 1,8% a.m.).
        cet=dec(option.get("cet")),
        monthly_rate=dec(data.get("monthly_interest_rate")),
        first_due_date=date.fromisoformat(str(first_due)[:10]) if first_due else None,
    )
