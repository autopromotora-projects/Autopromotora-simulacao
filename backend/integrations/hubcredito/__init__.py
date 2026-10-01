"""Parceiro Hub de Crédito (FGTS e CLT). Os imports ficam dentro das fábricas: nada da Hub é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import HubCreditoClient, HubCreditoConfig

    config = HubCreditoConfig.from_env()
    if config.use_fake:
        from .fake import FakeHubCreditoClient

        return FakeHubCreditoClient(config)
    return HubCreditoClient(config)


def build_fgts_adapter():
    from .fgts_adapter import HubCreditoFgtsAdapter

    return HubCreditoFgtsAdapter(_client())


def build_clt_adapter():
    from .clt_adapter import HubCreditoCltAdapter

    return HubCreditoCltAdapter(_client())


def login(login: str, password: str) -> str:
    client = _client()
    if client.config.use_fake:
        from .fake import fake_login

        return fake_login(login, password)
    return client.login(login, password)


def logout() -> None:
    from .client import logout as end_session

    end_session()


PARTNER = PartnerInfo(
    slug="hubcredito",
    name="Hub de Crédito",
    adapters={"fgts": build_fgts_adapter, "clt": build_clt_adapter},
    login=login,  # credenciais digitadas pelo usuário (página ou terminal); nada fixo no .env
    logout=logout,
)
