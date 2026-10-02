"""Parceiro Presença Bank. Os imports ficam dentro das fábricas: nada da Presença é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _config():
    from .client import PresencaConfig

    return PresencaConfig.from_env()


def build_clt_adapter():
    from .clt_adapter import PresencaCltAdapter

    from .client import PresencaClient

    return PresencaCltAdapter(PresencaClient(_config()))


def login(login: str, password: str) -> str:
    from .client import PresencaClient

    return PresencaClient(_config()).login(login, password)


def logout() -> None:
    from .client import logout as end_session

    end_session()


PARTNER = PartnerInfo(
    slug="presenca",
    name="Presença Bank",
    adapters={"clt": build_clt_adapter},
    login=login,  # credenciais digitadas pelo usuário (página ou terminal); nada fixo no .env
    logout=logout,
)
