from integrations.base.types import WebhookEvent

from .mappers import consult_from_webhook

CONSULT_TYPE = "private.consignment.consult.updated"


def parse(event: str, payload: dict | None) -> WebhookEvent:
    """Qualquer coisa que não seja um resultado de margem (inclusive o POST de validação
    de URL que a V8 faz ao registrar o webhook) é ignorada."""
    if event == "clt-consult" and isinstance(payload, dict) and payload.get("type") == CONSULT_TYPE:
        return WebhookEvent(consult=consult_from_webhook(payload)) if payload.get("consultId") else WebhookEvent()
    return WebhookEvent()
