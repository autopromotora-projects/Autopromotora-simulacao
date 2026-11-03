from abc import ABC, abstractmethod

from .types import (
    CltSimulationRequest, CltSimulationResult, ConsultRequest, ConsultResult, FeeTable, PartnerCapabilities,
    ProposalRequest, WebhookEvent,
)


class CltAdapter(ABC):
    """Contrato que todo parceiro de Crédito Privado CLT implementa. Erros: sempre PartnerError."""

    capabilities: PartnerCapabilities

    @abstractmethod
    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        """Gera o termo de consentimento, registra o aceite e inicia a consulta de margem.
        WEBHOOK/POLLING: devolve pending com external_id; o resultado chega por parse_webhook ou
        get_consult_result."""

    def get_consult_result(self, external_id: str) -> ConsultResult:
        """POLLING: estado atual da consulta. Chamado a cada leitura de uma consulta pendente."""
        raise NotImplementedError

    @abstractmethod
    def list_fee_tables(self, provider: str | None) -> list[FeeTable]: ...

    @abstractmethod
    def simulate(self, request: CltSimulationRequest) -> CltSimulationResult: ...

    def include_proposal(self, request: ProposalRequest) -> str:
        """capabilities.proposal: digita a proposta da simulação e devolve o número da proposta no parceiro."""
        raise NotImplementedError

    @abstractmethod
    def parse_webhook(self, event: str, payload: dict | None) -> WebhookEvent:
        """Nunca levanta exceção para payload inesperado: devolve WebhookEvent() (ignorado)."""
