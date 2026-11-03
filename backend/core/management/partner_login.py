"""Login no parceiro para os comandos de gestão, com as mesmas credenciais do .env usadas pelo servidor."""

from django.core.management.base import CommandError

from integrations.base import registry


def login(info) -> None:
    if info.login is None:
        raise CommandError(f"{info.slug} não tem login.")
    registry.env_login(info)
