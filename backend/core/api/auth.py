import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission

HEADER = "X-Internal-Api-Key"


class HasInternalApiKey(BasePermission):
    """Toda rota da API interna exige o header X-Internal-Api-Key (comparação em tempo constante)."""

    message = "Chave de API interna ausente ou inválida."

    def has_permission(self, request, view) -> bool:
        expected = settings.INTERNAL_API_KEY
        provided = request.headers.get(HEADER, "")
        return bool(expected) and hmac.compare_digest(provided.encode(), expected.encode())
