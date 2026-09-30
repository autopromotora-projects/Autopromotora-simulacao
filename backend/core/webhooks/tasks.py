"""Pipeline genérico de webhooks: inbox idempotente -> task -> adaptador -> handler do produto."""

import hashlib
import json
import logging

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.module_loading import import_string

from core import integration_log
from core.models import InboundWebhook
from integrations.base import registry

logger = logging.getLogger(__name__)


def receive(partner: str, event: str, body: bytes) -> InboundWebhook:
    """Loga, grava no inbox e agenda o processamento. Entregas repetidas não são reprocessadas."""
    try:
        payload = json.loads(body) if body.strip() else None
    except ValueError:
        payload = None
    log = integration_log.record(partner=partner, operation=f"webhook.{event}", direction="inbound",
                                 http_method="POST", status_code=200, request_body=body)
    key = hashlib.sha256(event.encode() + b":" + body).hexdigest()
    webhook, created = InboundWebhook.objects.get_or_create(
        partner=partner, idempotency_key=key, defaults={"event": event, "payload": payload, "log": log},
    )
    if created:
        transaction.on_commit(lambda: process_webhook.delay(str(webhook.pk)))
    else:
        InboundWebhook.objects.filter(pk=webhook.pk).update(duplicates=F("duplicates") + 1)
    return webhook


@shared_task(bind=True, max_retries=5)
def process_webhook(self, webhook_id: str) -> str:
    webhook = InboundWebhook.objects.get(pk=webhook_id)
    if webhook.status in (InboundWebhook.Status.PROCESSED, InboundWebhook.Status.IGNORED):
        return webhook.status
    try:
        product = registry.get_partner(webhook.partner).webhook_events[webhook.event]
        event = registry.get_adapter(product, webhook.partner).parse_webhook(webhook.event, webhook.payload)
        if event.ignored:
            webhook.status = InboundWebhook.Status.IGNORED
        else:
            import_string(settings.PRODUCT_WEBHOOK_HANDLERS[product])(webhook.partner, event)
            webhook.status = InboundWebhook.Status.PROCESSED
        webhook.processed_at = timezone.now()
        webhook.error = ""
    except Exception as exc:
        webhook.status, webhook.error = InboundWebhook.Status.FAILED, repr(exc)[:2000]
        logger.exception("Falha ao processar webhook %s", webhook_id)
        raise self.retry(exc=exc, countdown=2 ** self.request.retries * 10)
    finally:
        webhook.attempts += 1
        webhook.save()
    return webhook.status


@shared_task
def deliver_webhook(partner: str, event: str, payload: dict) -> None:
    """Entrega interna de webhook (usada pelos modos fake) pelo mesmo pipeline dos webhooks reais."""
    receive(partner, event, json.dumps(payload).encode())
