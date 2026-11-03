"""Login no parceiro pelo terminal para os comandos de gestão: não há credencial fixa no .env."""

from getpass import getpass

from django.core.management.base import CommandError

from core.correlation import set_partner_session


def login(info) -> None:
    """Pede login, senha e os campos extras do parceiro; a sessão fica ativa até o fim do comando."""
    if info.login is None:
        raise CommandError(f"{info.slug} não tem login.")
    username = input(f"{info.login_labels[0]}: ")
    password = getpass(f"{info.login_labels[1]}: ")
    extra = {name: input(f"{label}: ") for name, label in info.login_fields.items()}
    set_partner_session(None)
    set_partner_session(info.login(username, password, **extra))
