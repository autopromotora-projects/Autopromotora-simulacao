"""Registro partner_slug -> adaptador por produto.

Os módulos de parceiros (settings.PARTNER_MODULES) só são importados aqui, de forma
preguiçosa; o domínio nunca importa um parceiro diretamente.
Cada módulo expõe `PARTNER: PartnerInfo`.
"""

import functools
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module

from django.conf import settings

from core.correlation import get_partner_session
from core.errors import AppError
from integrations.base.errors import ErrorCode, PartnerError


@dataclass(frozen=True)
class PartnerInfo:
    slug: str
    name: str
    adapters: dict[str, Callable[[], object]]  # produto -> fábrica do adaptador
    webhook_secret: Callable[[], str] = lambda: ""
    webhook_events: dict[str, str] = field(default_factory=dict)  # evento da URL -> produto
    register_webhook: Callable[[str, str], None] | None = None  # (evento, url)
    # Login no parceiro: (login, senha, **extras) -> id de sessão. O token fica no cache sob a sessão atual
    # (core.correlation.get_partner_session); as credenciais são as do operador (core.operators), ver saved_login.
    login: Callable[..., str] | None = None
    # Campos extras do login, além de login/senha: nome -> rótulo. Vão para login() como argumentos nomeados.
    login_fields: dict[str, str] = field(default_factory=dict)
    login_labels: tuple[str, str] = ("Login", "Senha")  # rótulos dos campos login e senha na página


class PartnerNotAvailable(AppError):
    code = "PARTNER_NOT_AVAILABLE"
    http_status = 400
    default_message = "Parceiro não habilitado para este produto."


# Testes injetam parceiros aqui (slug -> PartnerInfo); tem precedência sobre settings.
overrides: dict[str, PartnerInfo] = {}


def enabled_partners() -> list[PartnerInfo]:
    slugs = list(dict.fromkeys([*settings.ENABLED_PARTNERS, *overrides]))
    return [get_partner(slug) for slug in slugs]


def get_partner(slug: str) -> PartnerInfo:
    if slug in overrides:
        return overrides[slug]
    if slug not in settings.ENABLED_PARTNERS or slug not in settings.PARTNER_MODULES:
        raise PartnerNotAvailable()
    return import_module(settings.PARTNER_MODULES[slug]).PARTNER


def partners_for(product: str) -> list[PartnerInfo]:
    return [p for p in enabled_partners() if product in p.adapters]


def get_adapter(product: str, slug: str):
    partner = get_partner(slug)
    if product not in partner.adapters:
        raise PartnerNotAvailable()
    adapter = partner.adapters[product]()
    return _OperatorSession(partner, adapter) if partner.login else adapter


def saved_login(partner: PartnerInfo) -> None:
    """Entra no parceiro com o login salvo do operador da sessão atual ("op:<id>")."""
    from core import operators

    data = operators.credential(operators.operator_id_of(get_partner_session()), partner.slug)
    if data is None:
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="operador sem login salvo",
                           message=f"Entre no {partner.name} para consultar neste banco.")
    partner.login(data["login"], data["senha"], **data["extras"])


class _OperatorSession:
    """Adaptador na sessão do operador: entra com o login salvo dele no primeiro uso e quando o token expira.

    Repetir a chamada uma vez é seguro: o erro de autenticação vem antes de o parceiro processar o pedido.
    """

    def __init__(self, partner: PartnerInfo, adapter):
        self._partner, self._adapter = partner, adapter

    def __getattr__(self, name):
        attr = getattr(self._adapter, name)
        if not callable(attr):
            return attr

        @functools.wraps(attr)
        def call(*args, **kwargs):
            try:
                return attr(*args, **kwargs)
            except PartnerError as exc:
                if exc.code != ErrorCode.PARTNER_AUTH_ERROR:
                    raise
                saved_login(self._partner)
                return attr(*args, **kwargs)

        return call
