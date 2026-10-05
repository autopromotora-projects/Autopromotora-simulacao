"""Registro partner_slug -> adaptador por produto.

Os módulos de parceiros (settings.PARTNER_MODULES) só são importados aqui, de forma
preguiçosa; o domínio nunca importa um parceiro diretamente.
Cada módulo expõe `PARTNER: PartnerInfo`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module

from django.conf import settings

from core.errors import AppError


@dataclass(frozen=True)
class PartnerInfo:
    slug: str
    name: str
    adapters: dict[str, Callable[[], object]]  # produto -> fábrica do adaptador
    webhook_secret: Callable[[], str] = lambda: ""
    webhook_events: dict[str, str] = field(default_factory=dict)  # evento da URL -> produto
    register_webhook: Callable[[str, str], None] | None = None  # (evento, url)
    # Parceiro cujas credenciais o usuário digita na página: (login, senha) -> id de sessão.
    # O id volta no header X-Partner-Session e o adaptador lê via core.correlation.get_partner_session.
    login: Callable[..., str] | None = None
    # Campos extras do login, além de login/senha: nome -> rótulo. Vão para login() como argumentos nomeados.
    login_fields: dict[str, str] = field(default_factory=dict)
    login_labels: tuple[str, str] = ("Login", "Senha")  # rótulos dos campos login e senha na página
    logout: Callable[[], None] | None = None  # encerra a sessão do header X-Partner-Session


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
    return partner.adapters[product]()
