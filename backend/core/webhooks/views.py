import hmac

from django.http import Http404, HttpResponse
from django.views.decorators.http import require_POST

from integrations.base import registry

from .tasks import receive


@require_POST
def partner_webhook(request, partner, event, secret):
    """POST /webhooks/<partner>/<event>/<secret>/ — segredo inválido ou rota desconhecida -> 404."""
    try:
        info = registry.get_partner(partner)
    except registry.PartnerNotAvailable:
        raise Http404
    expected = info.webhook_secret()
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()) or event not in info.webhook_events:
        raise Http404
    receive(partner, event, request.body)
    return HttpResponse(status=200)
