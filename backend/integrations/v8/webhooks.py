from integrations.base.types import WebhookEvent

from .mappers import balance_from_webhook, consult_from_webhook

BALANCE_TYPES = {"balance.status.received.success", "balance.status.received.fail"}
CONSULT_TYPE = "private.consignment.consult.updated"


def parse(event: str, payload: dict | None) -> WebhookEvent:
    """Qualquer coisa que não seja um resultado de saldo/margem (inclusive o POST de validação
    de URL que a V8 faz ao registrar o webhook) é ignorada."""
    if event == "clt-consult" and isinstance(payload, dict) and payload.get("type") == CONSULT_TYPE:
        return WebhookEvent(consult=consult_from_webhook(payload)) if payload.get("consultId") else WebhookEvent()
    if event != "balance" or not isinstance(payload, dict) or payload.get("type") not in BALANCE_TYPES:
        return WebhookEvent()
    if not payload.get("documentNumber"):
        return WebhookEvent()
    return WebhookEvent(balance=balance_from_webhook(payload))
