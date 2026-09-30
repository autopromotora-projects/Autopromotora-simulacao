from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.fgts import FgtsAdapter
from integrations.base.types import (
    BalanceMode, BalanceResult, BalanceStatus, PartnerCapabilities, Provider, SimulationRequest,
)

from . import mappers, webhooks
from .client import V8Client

CAPABILITIES = PartnerCapabilities(
    products=frozenset({"fgts"}),
    providers=(Provider("bms", "BMS"), Provider("qi", "QI Tech"), Provider("cartos", "Cartos")),
    balance_mode=BalanceMode.WEBHOOK,
    requires_fee_table=True,
    min_installments=2,
    max_installments=10,  # VERIFICAR COM V8: máximo de parcelas antecipáveis
)


class V8FgtsAdapter(FgtsAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client: V8Client):
        self.client = client

    def _provider(self, provider: str | None) -> str:
        if provider not in self.capabilities.provider_slugs():
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Instituição financeira inválida para a V8.")
        return mappers.provider_out(provider, self.client.config.provider_uppercase)

    def start_balance_query(self, cpf, provider):
        # VERIFICAR COM V8: a resposta pode ser null ou {"solicitacao_id": ...}; o id útil
        # (balanceId) só chega no webhook, então a resposta é só logada.
        self.client.request("fgts.balance.start", "POST", "/fgts/balance",
                            json={"documentNumber": cpf, "provider": self._provider(provider)})
        return BalanceResult(BalanceStatus.PENDING, cpf, provider)

    def get_balance_result(self, cpf, provider):
        self._provider(provider)
        body = self.client.request("fgts.balance.get", "GET", "/fgts/balance", params={"search": cpf}) or {}
        # ponytail: lê só a 1ª página; a busca é por CPF, então paginação só importa com >10 consultas do mesmo CPF.
        items = [i for i in body.get("data") or [] if mappers.provider_in(i.get("provider")) == provider]
        latest = max(items, key=lambda i: i.get("createdAt") or "", default=None)
        return mappers.balance_from_listing(latest, cpf, provider)

    def clear_balance_cache(self, cpf, provider):
        self.client.request("fgts.balance.clear_cache", "DELETE", f"/fgts/balance/cache/{cpf}")

    def list_fee_tables(self, provider):
        body = self.client.request("fgts.fee_tables", "GET", "/fgts/simulations/fees/new",
                                   params={"provider": self._provider(provider)}) or []
        return [mappers.fee_table(item) for item in body if item.get("active") is True]

    def simulate(self, request: SimulationRequest):
        body = self.client.request("fgts.simulate", "POST", "/fgts/simulations", json={
            "simulationFeesId": request.fee_table_id,
            "balanceId": request.balance_external_id,
            "targetAmount": float(request.target_amount or 0),
            "documentNumber": request.cpf,
            "desiredInstallments": [
                {"totalAmount": float(i.amount), "dueDate": i.due_date.isoformat()} for i in request.installments
            ],
            "provider": self._provider(request.provider),
        })
        return mappers.simulation(body or {})

    def parse_webhook(self, event, payload):
        return webhooks.parse(event, payload)

    def register_webhook(self, path: str, url: str) -> None:
        self.client.request(f"webhook.register.{path}", "POST", f"/user/webhook/{path}", json={"url": url})
