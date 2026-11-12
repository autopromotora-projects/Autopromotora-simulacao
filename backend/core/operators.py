"""Operadores: login no sistema (CPF + senha) e os logins de cada um nos bancos, criptografados com CREDENTIALS_KEY.

A sessão do navegador é um token opaco no cache -> id do operador. Nas chamadas aos bancos a sessão do parceiro
(core.correlation) é "op:<id>": o token de cada banco fica no cache sob ela e vale para todas as abas do operador.
"""

import json
import secrets

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured

from core.correlation import get_partner_session
from core.cpf import is_valid_cpf, normalize_cpf
from core.errors import AppError

SESSION_TTL = 12 * 3600
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60


class NotLoggedIn(AppError):
    code = "NOT_LOGGED_IN"
    http_status = 401
    default_message = "Entre no sistema com seu CPF e senha."


class InvalidLogin(AppError):
    code = "INVALID_LOGIN"
    http_status = 401
    default_message = "CPF ou senha inválidos."


class OperatorNotFound(AppError):
    code = "OPERATOR_NOT_FOUND"
    http_status = 404
    default_message = "Primeiro acesso: confirme a senha para criar seu usuário."


def _fernet() -> Fernet:
    if not settings.CREDENTIALS_KEY:
        raise ImproperlyConfigured("Defina CREDENTIALS_KEY no .env (Fernet.generate_key()).")
    return Fernet(settings.CREDENTIALS_KEY)


def encrypt(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt(secret: str) -> dict:
    return json.loads(_fernet().decrypt(secret.encode()))


def partner_session(operator_id: int) -> str:
    return f"op:{operator_id}"


def operator_id_of(session: str) -> int | None:
    value = session.removeprefix("op:")
    return int(value) if session.startswith("op:") and value.isdigit() else None


def current_id() -> int:
    """Operador da requisição atual (header X-Operator-Session, resolvido no middleware)."""
    if operator_id := operator_id_of(get_partner_session()):
        return operator_id
    raise NotLoggedIn()


def login(cpf: str, password: str, create: bool = False) -> str:
    """CPF + senha -> token da sessão. CPF novo só vira operador com create=True (o frontend pede a confirmação)."""
    from core.models import Operator

    cpf = normalize_cpf(cpf)
    if not is_valid_cpf(cpf):
        raise AppError("CPF inválido.", code="INVALID_REQUEST", http_status=400)
    failures_key = f"operator:failures:{cpf}"
    if (cache.get(failures_key) or 0) >= MAX_FAILURES:
        raise InvalidLogin("Muitas tentativas. Tente de novo em 15 minutos.")
    operator = Operator.objects.filter(cpf=cpf).first()
    if operator is None:
        if not create:
            raise OperatorNotFound()
        if len(password) < 8:
            raise AppError("A senha precisa de pelo menos 8 caracteres.", code="INVALID_REQUEST", http_status=400)
        operator = Operator.objects.create(cpf=cpf, password=make_password(password))
    elif not check_password(password, operator.password):
        cache.add(failures_key, 0, LOCK_SECONDS)
        cache.incr(failures_key)
        raise InvalidLogin()
    cache.delete(failures_key)
    token = secrets.token_urlsafe(32)
    cache.set(f"operator:auth:{token}", operator.pk, SESSION_TTL)
    return token


def operator_for(token: str) -> int | None:
    return cache.get(f"operator:auth:{token}") if token else None


def logout(token: str) -> None:
    if token:
        cache.delete(f"operator:auth:{token}")


def save_credential(operator_id: int, partner: str, data: dict) -> None:
    from core.models import PartnerCredential

    PartnerCredential.objects.update_or_create(operator_id=operator_id, partner=partner,
                                               defaults={"secret": encrypt(data)})


def credential(operator_id: int | None, partner: str) -> dict | None:
    from core.models import PartnerCredential

    saved = operator_id and PartnerCredential.objects.filter(operator_id=operator_id, partner=partner).first()
    return decrypt(saved.secret) if saved else None


def connected(operator_id: int | None) -> set[str]:
    from core.models import PartnerCredential

    if not operator_id:
        return set()
    return set(PartnerCredential.objects.filter(operator_id=operator_id).values_list("partner", flat=True))
