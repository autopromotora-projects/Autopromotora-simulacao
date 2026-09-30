from abc import ABC, abstractmethod

from .types import (
    CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable, PartnerCapabilities,
    WebhookEvent,
)


class CltAdapter(ABC):
    """Contrato que todo parceiro de Crédito Privado CLT implementa. Erros: sempre PartnerError."""

    capabilities: PartnerCapabilities

    @abstractmethod
    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        """Gera o termo de consentimento, registra o aceite e inicia a consulta de margem.
        WEBHOOK: devolve pending com external_id; o resultado chega por parse_webhook."""

    @abstractmethod
    def list_fee_tables(self, provider: str | None) -> list[FeeTable]: ...

    @abstractmethod
    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult: ...

    @abstractmethod
    def parse_webhook(self, event: str, payload: dict | None) -> WebhookEvent:
        """Nunca levanta exceção para payload inesperado: devolve WebhookEvent() (ignorado)."""
