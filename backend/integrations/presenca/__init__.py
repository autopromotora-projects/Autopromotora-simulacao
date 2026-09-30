"""Parceiro Presença Bank. Os imports ficam dentro das fábricas: nada da Presença é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _config():
    from .client import PresencaConfig

    return PresencaConfig.from_env()


def build_clt_adapter():
    from .clt_adapter import PresencaCltAdapter

    config = _config()
    if config.use_fake:
        from .fake import FakePresencaClient

        return PresencaCltAdapter(FakePresencaClient(config))
    from .client import PresencaClient

    return PresencaCltAdapter(PresencaClient(config))


def login(login: str, password: str) -> str:
    config = _config()
    if config.use_fake:
        from .fake import fake_login

        return fake_login(login, password)
    from .client import PresencaClient

    return PresencaClient(config).login(login, password)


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
