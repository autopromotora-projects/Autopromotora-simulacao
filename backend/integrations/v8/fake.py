"""V8 fake, só para os testes (registry.overrides["v8"] = PARTNER): fluxo completo sem rede, inclusive webhooks.

O resultado é decidido pelo 1º dígito do CPF:
  FGTS: 9 -> falha: cliente não autorizou a instituição   8 -> falha: sem saldo
  CLT:  9 -> reprovado na análise de crédito              8 -> falha na consulta de margem
  7 -> parceiro indisponível (erro ao iniciar)             demais -> sucesso
O webhook fake usa o payload no formato da V8 e passa pelo mesmo pipeline dos webhooks reais.
"""

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.core.cache import cache
from django.db import transaction

from core import integration_log
from core.correlation import partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import BalanceResult, BalanceStatus, ConsultResult

from . import PARTNER as V8_PARTNER, mappers
from .auth import session_key
from .client import V8Config
from .clt_adapter import V8CltAdapter
from .fgts_adapter import V8FgtsAdapter

FEE_TABLES = [  # formato da resposta de GET /fgts/simulations/fees/new
    {"active": True, "default": True, "simulation_fees": {
        "id_simulation_fees": "13c4c16a-0ace-4cca-af52-323ddf2c0894", "label": "milhas",
        "monthly_interest_rates": 1.8, "annual_interest_fees": 0.23872053}},
    {"active": True, "default": False, "simulation_fees": {
        "id_simulation_fees": "8beaa78b-b7ba-4f48-853e-de9f322be42f", "label": "turbo",
        "monthly_interest_rates": 1.99, "annual_interest_fees": 0.26692418}},
    {"active": False, "default": False, "simulation_fees": {
        "id_simulation_fees": "cd67cb02-c49d-457e-bfa9-a99316eb9dfe", "label": "inativa",
        "monthly_interest_rates": 1.5, "annual_interest_fees": 0.19561817}},
]


def webhook_payload(cpf: str, provider: str | None) -> dict:
    base = {"documentNumber": cpf, "provider": provider, "timestamp": datetime.now(timezone.utc).isoformat()}
    if cpf.startswith("9"):
        return {**base, "type": "balance.status.received.fail", "errorMessage":
                "Não foi possível consultar o saldo no momento! - Instituição Fiduciária não possui "
                "autorização do Trabalhador para Operação Fiduciária."}
    if cpf.startswith("8"):
        return {**base, "type": "balance.status.received.fail", "errorMessage": "Cliente sem saldo disponível."}
    year = date.today().year + 1
    installments = [{"dueDate": f"{year + i}-{int(cpf[2]) % 12 + 1:02d}-01", "amount": round(400 - i * 35.5, 2)}
                    for i in range(7)]
    return {**base, "type": "balance.status.received.success", "balanceId": f"fake-{provider}-{cpf}",
            "balance": str(round(sum(i["amount"] for i in installments), 2)), "installments": installments}


def fake_login(username: str, password: str) -> str:
    """Aceita qualquer login; a senha "errada" é recusada."""
    if password == "errada":
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="fake", message="E-mail ou senha da V8 inválidos.")
    session = partner_session_for_login()
    cache.set(session_key(session), "fake-token", 3600)
    return session


class FakeV8FgtsAdapter(V8FgtsAdapter):
    def __init__(self, config):
        self.config = config

    def _provider(self, provider):
        if provider not in self.capabilities.provider_slugs():
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Instituição financeira inválida para a V8.")
        return provider

    def start_balance_query(self, cpf, provider):
        self._provider(provider)
        if cpf.startswith("7"):
            raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original="fake: indisponível")
        integration_log.record(partner="v8", operation="fgts.balance.start (fake)", direction="outbound",
                               request_body={"documentNumber": cpf, "provider": provider})
        from core.webhooks.tasks import deliver_webhook  # evita import circular no carregamento

        transaction.on_commit(lambda: deliver_webhook.apply_async(
            args=["v8", "balance", webhook_payload(cpf, provider)], countdown=0))
        return BalanceResult(BalanceStatus.PENDING, cpf, provider)

    def get_balance_result(self, cpf, provider):
        self._provider(provider)
        return mappers.balance_from_webhook(webhook_payload(cpf, provider))

    def clear_balance_cache(self, cpf, provider):
        pass

    def list_fee_tables(self, provider):
        self._provider(provider)
        return [mappers.fee_table(t) for t in FEE_TABLES if t["active"]]

    def simulate(self, request):
        self._provider(request.provider)
        table = next((t for t in self.list_fee_tables(request.provider) if t.id == request.fee_table_id), None)
        if table is None:
            raise PartnerError(ErrorCode.INVALID_REQUEST, original="fake: tabela inexistente")
        rate = table.monthly_rate / 100
        today = date.today()
        # Valor presente de cada parcela, descontado pela taxa mensal.
        present = sum(i.amount / (1 + rate) ** Decimal(max((i.due_date - today).days, 0) / 30)
                      for i in request.installments)
        total = sum(i.amount for i in request.installments)
        iof, tc = (present * Decimal("0.0038")).quantize(Decimal("0.01")), Decimal("0")
        emission = present.quantize(Decimal("0.01"))
        return mappers.simulation({
            "id": f"fake-sim-{request.cpf}", "availableBalance": emission - iof, "emissionAmount": emission,
            "iof": iof, "tc": tc, "tax": table.monthly_rate, "cet": rate + Decimal("0.002"),
            "annualCet": table.annual_rate / 100 + Decimal("0.03"), "totalBalance": total,
            "totalInstallments": len(request.installments),
        })

    def register_webhook(self, path, url):
        integration_log.record(partner="v8", operation=f"webhook.register.{path} (fake)",
                               direction="outbound", request_body={"url": url})


# --- Crédito Privado CLT -----------------------------------------------------

CLT_CONFIGS = {"configs": [  # formato da resposta de GET /private-consignment/simulation/configs
    {"id": "8dd56cfa-5c86-413b-a973-69d3d1ad3c16", "slug": "clt-padrao", "monthly_interest_rate": "3.49",
     "limit_days_to_disburse": 5, "number_of_installments": ["6", "12", "18", "24"]},
    {"id": "5b0c9a2e-1f7d-4c43-9a55-0e4e2f4c7d11", "slug": "clt-longo", "monthly_interest_rate": "3.99",
     "limit_days_to_disburse": 5, "number_of_installments": ["12", "24", "36"]},
]}


def consult_webhook_payload(consult_id: str, cpf: str) -> dict:
    base = {"type": "private.consignment.consult.updated", "timestamp": datetime.now(timezone.utc).isoformat(),
            "consultId": consult_id, "availableMarginValue": None, "admissionDateMonthsDifference": None,
            "simulationLimit": None}
    if cpf.startswith("9"):
        return {**base, "status": "REJECTED"}
    if cpf.startswith("8"):
        return {**base, "status": "FAILED"}
    return {**base, "status": "SUCCESS", "availableMarginValue": "350.00", "admissionDateMonthsDifference": 67,
            "simulationLimit": {"monthMin": 49, "monthMax": 72, "installmentsMin": 6, "installmentsMax": 24,
                                "valueMin": 800, "valueMax": 25000}}


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


class FakeV8CltAdapter(V8CltAdapter):
    def __init__(self, config):
        self.config = config

    def _provider(self, provider):
        if provider not in self.capabilities.provider_slugs():
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Instituição financeira inválida para a V8.")
        return provider

    def start_consult(self, request):
        self._provider(request.provider)
        if request.cpf.startswith("7"):
            raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original="fake: indisponível")
        consult_id = str(uuid.uuid4())
        integration_log.record(partner="v8", operation="clt.consult.create (fake)", direction="outbound",
                               request_body={"borrowerDocumentNumber": request.cpf}, response_body={"id": consult_id})
        from core.webhooks.tasks import deliver_webhook

        transaction.on_commit(lambda: deliver_webhook.apply_async(
            args=["v8", "clt-consult", consult_webhook_payload(consult_id, request.cpf)],
            countdown=0))
        return ConsultResult(BalanceStatus.PENDING, consult_id)

    def list_fee_tables(self, provider):
        self._provider(provider)
        return [mappers.clt_fee_table(c) for c in CLT_CONFIGS["configs"]]

    def simulate(self, request):
        """Tabela Price: parcela = valor * i / (1 - (1 + i)^-n)."""
        self._provider(request.provider)
        table = next((t for t in self.list_fee_tables(request.provider) if t.id == request.fee_table_id), None)
        if table is None:
            raise PartnerError(ErrorCode.INVALID_REQUEST, original="fake: tabela inexistente")
        rate, n = table.monthly_rate / 100, request.installments
        factor = rate / (1 - (1 + rate) ** -n)
        if request.installment_value is not None:
            installment = request.installment_value
            principal = _q(installment / factor)
        else:
            principal = request.disbursed_amount
            installment = _q(principal * factor)
        iof = _q(principal * Decimal("0.0038") + principal * Decimal("0.000082") * min(n * 30, 365))
        first_due = date.today() + timedelta(days=30)
        return mappers.clt_simulation({
            "id_simulation": str(uuid.uuid4()), "number_of_installments": n, "monthly_interest_rate": table.monthly_rate,
            "installment_value": installment, "operation_amount": _q(installment * n),
            "issue_amount": _q(principal + iof), "disbursed_issue_amount": principal,
            "disbursement_option": {"iof_amount": iof, "cet": _q(table.monthly_rate + Decimal("0.35")),
                                    "first_due_date": first_due.isoformat()},
        })


PARTNER = replace(V8_PARTNER, adapters={"fgts": lambda: FakeV8FgtsAdapter(V8Config()), "clt": lambda: FakeV8CltAdapter(V8Config())},
                  login=lambda username, password, **_: fake_login(username, password))
