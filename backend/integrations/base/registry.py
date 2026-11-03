"""Registro partner_slug -> adaptador por produto.

Os módulos de parceiros (settings.PARTNER_MODULES) só são importados aqui, de forma
preguiçosa; o domínio nunca importa um parceiro diretamente.
Cada módulo expõe `PARTNER: PartnerInfo`.
"""

import functools
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module

from django.conf import settings

from core.correlation import set_partner_session
from core.errors import AppError
from integrations.base.errors import ErrorCode, PartnerError

ENV_SESSION = "env"  # sessão única do servidor: o token de cada parceiro fica nela


@dataclass(frozen=True)
class PartnerInfo:
    slug: str
    name: str
    adapters: dict[str, Callable[[], object]]  # produto -> fábrica do adaptador
    webhook_secret: Callable[[], str] = lambda: ""
    webhook_events: dict[str, str] = field(default_factory=dict)  # evento da URL -> produto
    register_webhook: Callable[[str, str], None] | None = None  # (evento, url)
    # Login no parceiro: (login, senha, **extras) -> id de sessão. O token fica no cache sob a sessão atual
    # (core.correlation.get_partner_session); as credenciais vêm do .env (ver env_login).
    login: Callable[..., str] | None = None
    # Extras do login, além de login/senha. Cada um vem de <SLUG>_<EXTRA> no .env e vai para login() por nome.
    login_fields: tuple[str, ...] = ()
    login_env: tuple[str, str] | None = None  # variáveis de login/senha; padrão <SLUG>_LOGIN e <SLUG>_PASSWORD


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
    return _EnvSession(partner, adapter) if partner.login else adapter


def env_login(partner: PartnerInfo) -> None:
    """Entra no parceiro com as credenciais do .env; o token fica na sessão do servidor (ENV_SESSION)."""
    prefix = partner.slug.upper()
    names = partner.login_env or (f"{prefix}_LOGIN", f"{prefix}_PASSWORD")
    extras = {name: f"{prefix}_{name.upper()}" for name in partner.login_fields}
    values = {var: os.environ.get(var, "").strip() for var in (*names, *extras.values())}
    if missing := [var for var, value in values.items() if not value]:
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original=f"faltam {missing}",
                           message=f"Credenciais do {partner.name} não configuradas no .env: {', '.join(missing)}.")
    set_partner_session(ENV_SESSION)
    partner.login(values[names[0]], values[names[1]], **{name: values[var] for name, var in extras.items()})


class _EnvSession:
    """Adaptador na sessão do servidor: entra pelo .env no primeiro uso e de novo quando o token expira.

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
            set_partner_session(ENV_SESSION)
            try:
                return attr(*args, **kwargs)
            except PartnerError as exc:
                if exc.code != ErrorCode.PARTNER_AUTH_ERROR:
                    raise
                env_login(self._partner)
                return attr(*args, **kwargs)

        return call
