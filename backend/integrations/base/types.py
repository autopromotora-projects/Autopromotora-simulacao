"""Tipos normalizados entre domínio e adaptadores.

Convenções: dinheiro e taxas em Decimal; taxas em PERCENTUAL (1.8 = 1,8%);
datas em date; CPF só dígitos; provider em minúsculas (ou None).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class BalanceMode(StrEnum):
    SYNC = "sync"
    WEBHOOK = "webhook"
    POLLING = "polling"


class BalanceStatus(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    FAIL = "fail"


@dataclass(frozen=True)
class Provider:
    slug: str
    name: str


@dataclass(frozen=True)
class PartnerCapabilities:
    products: frozenset[str]
    providers: tuple[Provider, ...]
    balance_mode: BalanceMode
    requires_fee_table: bool
    min_installments: int
    max_installments: int
    proposal: bool = False  # CLT: o parceiro aceita a inclusão (digitação) da proposta via API

    def provider_slugs(self) -> set[str]:
        return {p.slug for p in self.providers}


@dataclass(frozen=True)
class Installment:
    due_date: date
    amount: Decimal


@dataclass(frozen=True)
class BalanceResult:
    status: BalanceStatus
    cpf: str
    provider: str | None
    external_id: str | None = None
    amount: Decimal | None = None
    installments: tuple[Installment, ...] = ()
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class FeeTable:
    id: str
    label: str
    monthly_rate: Decimal | None
    annual_rate: Decimal | None
    is_default: bool = False
    installment_options: tuple[int, ...] = ()  # CLT: prazos aceitos pela tabela; vazio = sem restrição


@dataclass(frozen=True)
class SimulationRequest:
    cpf: str
    provider: str | None
    balance_external_id: str | None
    fee_table_id: str | None
    target_amount: Decimal
    installments: tuple[Installment, ...]


@dataclass(frozen=True)
class SimulationResult:
    external_id: str | None
    available_balance: Decimal | None
    emission_amount: Decimal | None
    iof: Decimal | None
    tc: Decimal | None
    cet: Decimal | None
    annual_cet: Decimal | None
    monthly_rate: Decimal | None
    total_balance: Decimal | None
    total_installments: int | None
    bank: str = ""  # bancarizadora que aprovou (parceiros que cotam em várias)


# --- Crédito Privado CLT -----------------------------------------------------

@dataclass(frozen=True)
class Phone:
    country_code: str
    area_code: str
    number: str


@dataclass(frozen=True)
class Device:
    os: str
    model: str
    name: str
    type: str  # "mobile" | "desktop" | "tablet"


@dataclass(frozen=True)
class ConsultRequest:
    """Dados do termo de consentimento. Enviar o request já implica o aceite do cliente."""

    cpf: str
    provider: str | None
    name: str
    gender: str  # "male" | "female"
    birth_date: date
    email: str
    phone: Phone
    device: Device


@dataclass(frozen=True)
class SimulationLimits:
    installments_min: int
    installments_max: int
    value_min: Decimal | None
    value_max: Decimal | None


@dataclass(frozen=True)
class ConsultResult:
    """Consulta de margem. external_id é o id do parceiro que liga as próximas etapas."""

    status: BalanceStatus
    external_id: str
    available_margin: Decimal | None = None
    limits: SimulationLimits | None = None
    error_code: str | None = None
    error_message: str | None = None
    action_url: str | None = None  # pending: link que o cliente precisa abrir (ex.: aceite do termo no parceiro)


@dataclass(frozen=True)
class CltSimulationRequest:
    consult_external_id: str
    provider: str | None
    fee_table_id: str
    installments: int
    disbursed_amount: Decimal | None  # informe este OU installment_value
    installment_value: Decimal | None


@dataclass(frozen=True)
class CltSimulationResult:
    external_id: str | None
    installments: int | None
    installment_value: Decimal | None
    disbursed_amount: Decimal | None
    operation_amount: Decimal | None
    issue_amount: Decimal | None
    iof: Decimal | None
    cet: Decimal | None
    monthly_rate: Decimal | None
    first_due_date: date | None
    bank: str = ""  # bancarizadora que aprovou (parceiros que cotam em várias)


@dataclass(frozen=True)
class Address:
    street: str
    number: str
    zip_code: str  # só dígitos
    district: str
    city: str
    state: str  # UF, ex.: "SP"


@dataclass(frozen=True)
class BankAccount:
    account_type: str  # "checking" | "savings" | "salary"
    bank: str
    branch: str
    branch_digit: str
    account: str
    account_digit: str


@dataclass(frozen=True)
class ProposalRequest:
    """Inclusão (digitação) da proposta a partir de uma simulação. Os dados vão só para o parceiro."""

    simulation_external_id: str
    cpf: str
    phone: Phone
    address: Address
    bank_account: BankAccount


@dataclass(frozen=True)
class WebhookEvent:
    """Sem balance nem consult: evento ignorado (validação de URL, tipo desconhecido)."""

    balance: BalanceResult | None = None
    consult: ConsultResult | None = None

    @property
    def ignored(self) -> bool:
        return self.balance is None and self.consult is None
