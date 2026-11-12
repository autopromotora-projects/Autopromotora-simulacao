import hashlib
import hmac
import secrets

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.throttling import SimpleRateThrottle

HEADER = "X-Internal-Api-Key"


def new_key() -> str:
    return "sk_" + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class HasInternalApiKey(BasePermission):
    """Toda rota da API exige X-Internal-Api-Key: a INTERNAL_API_KEY (frontend) ou a chave ativa de um integrador."""

    message = "Chave de API interna ausente ou inválida."

    def has_permission(self, request, view) -> bool:
        from core.models import ApiClient

        provided = request.headers.get(HEADER, "")
        expected = settings.INTERNAL_API_KEY
        if expected and hmac.compare_digest(provided.encode(), expected.encode()):
            return True
        return bool(provided) and ApiClient.objects.filter(key_hash=hash_key(provided), active=True).exists()


class ApiClientRateThrottle(SimpleRateThrottle):
    """Limite por chave de integrador (API_CLIENT_RATE). A chave do frontend é compartilhada por todos os
    operadores, então fica fora deste limite."""

    scope = "api_client"

    def get_cache_key(self, request, view):
        provided = request.headers.get(HEADER, "")
        expected = settings.INTERNAL_API_KEY
        if not provided or (expected and hmac.compare_digest(provided.encode(), expected.encode())):
            return None
        return self.cache_format % {"scope": self.scope, "ident": hash_key(provided)}
