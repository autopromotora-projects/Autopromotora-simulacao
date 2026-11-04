from integrations.base.clt import CltAdapter
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import (
    BalanceMode, BalanceStatus, CltSimulationRequest, ConsultRequest, ConsultResult, PartnerCapabilities, Provider,
)

from . import mappers, webhooks
from .client import V8Client

CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(Provider("qi", "QI Tech"),),
    balance_mode=BalanceMode.WEBHOOK,  # resultado da consulta de margem chega pelo webhook
    requires_fee_table=True,
    # Faixa geral; a faixa real de cada cliente vem em simulationLimit da consulta de margem.
    min_installments=6,
    max_installments=24,  # VERIFICAR COM V8: prazo máximo do produto
)


class V8CltAdapter(CltAdapter):
    capabilities = CAPABILITIES

    def __init__(self, client: V8Client):
        self.client = client

    def _provider(self, provider: str | None) -> str:
        if provider not in self.capabilities.provider_slugs():
            raise PartnerError(ErrorCode.INVALID_REQUEST, message="Instituição financeira inválida para a V8.")
        return provider.upper()  # a doc do CLT sempre usa "QI"

    def start_consult(self, request: ConsultRequest) -> ConsultResult:
        body = self.client.request("clt.consult.create", "POST", "/private-consignment/consult", json={
            "borrowerDocumentNumber": request.cpf,
            "gender": request.gender,
            "birthDate": request.birth_date.isoformat(),
            "signerName": request.name,
            "signerEmail": request.email,
            "signerPhone": {
                "phoneNumber": request.phone.number,
                "countryCode": request.phone.country_code,
                "areaCode": request.phone.area_code,
            },
            # VERIFICAR COM V8: a doc lista "provider" dentro de signerPhone; enviamos no nível raiz.
            "provider": self._provider(request.provider),
        }) or {}
        consult_id = body.get("id") if isinstance(body, dict) else None
        if not consult_id:
            raise PartnerError(ErrorCode.UNKNOWN, original=f"consult sem id: {body!r}")
        self.client.request("clt.consult.authorize", "POST", f"/private-consignment/consult/{consult_id}/authorize",
                            json={"operationalSystem": request.device.os, "deviceModel": request.device.model,
                                  "deviceName": request.device.name, "deviceType": request.device.type})
        return ConsultResult(BalanceStatus.PENDING, consult_id)

    def list_fee_tables(self, provider):
        self._provider(provider)
        body = self.client.request("clt.fee_tables", "GET", "/private-consignment/simulation/configs") or {}
        return [mappers.clt_fee_table(item) for item in body.get("configs") or []]

    def simulate(self, request: CltSimulationRequest):
        payload = {
            "consult_id": request.consult_external_id,
            "config_id": request.fee_table_id,
            "number_of_installments": request.installments,
            "provider": self._provider(request.provider),
        }
        # VERIFICAR COM V8: a doc mostra os dois campos; enviamos só o que o usuário informou.
        if request.disbursed_amount is not None:
            payload["disbursed_amount"] = float(request.disbursed_amount)
        if request.installment_value is not None:
            payload["installment_face_value"] = float(request.installment_value)
        return mappers.clt_simulation(
            self.client.request("clt.simulate", "POST", "/private-consignment/simulation", json=payload) or {})

    def parse_webhook(self, event, payload):
        return webhooks.parse(event, payload)

    def register_webhook(self, path: str, url: str) -> None:
        self.client.request(f"webhook.register.{path}", "POST", f"/user/webhook/{path}", json={"url": url})
