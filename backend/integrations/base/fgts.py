from abc import ABC, abstractmethod

from .types import BalanceResult, FeeTable, PartnerCapabilities, SimulationRequest, SimulationResult, WebhookEvent


class FgtsAdapter(ABC):
    """Contrato que todo parceiro de FGTS implementa. Erros: sempre PartnerError."""

    capabilities: PartnerCapabilities

    @abstractmethod
    def start_balance_query(self, cpf: str, provider: str | None) -> BalanceResult:
        """SYNC: devolve success/fail. WEBHOOK/POLLING: devolve pending."""

    @abstractmethod
    def get_balance_result(self, cpf: str, provider: str | None) -> BalanceResult:
        """Estado atual da consulta (usado no polling)."""

    @abstractmethod
    def clear_balance_cache(self, cpf: str, provider: str | None) -> None: ...

    @abstractmethod
    def list_fee_tables(self, provider: str | None) -> list[FeeTable]:
        """Somente tabelas ativas."""

    @abstractmethod
    def simulate(self, request: SimulationRequest) -> SimulationResult: ...

    @abstractmethod
    def parse_webhook(self, event: str, payload: dict | None) -> WebhookEvent:
        """Nunca levanta exceção para payload inesperado: devolve WebhookEvent() (ignorado)."""
