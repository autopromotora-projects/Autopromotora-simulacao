"""Parceiro Hub de Crédito (FGTS e CLT). Os imports ficam dentro das fábricas: nada da Hub é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import HubCreditoClient, HubCreditoConfig

    return HubCreditoClient(HubCreditoConfig.from_env())


def build_fgts_adapter():
    from .fgts_adapter import HubCreditoFgtsAdapter

    return HubCreditoFgtsAdapter(_client())


def build_clt_adapter():
    from .clt_adapter import HubCreditoCltAdapter

    return HubCreditoCltAdapter(_client())


def login(login: str, password: str) -> str:
    return _client().login(login, password)


PARTNER = PartnerInfo(
    slug="hubcredito",
    name="Hub de Crédito",
    adapters={"fgts": build_fgts_adapter, "clt": build_clt_adapter},
    login=login,  # credenciais no .env: HUBCREDITO_LOGIN e HUBCREDITO_PASSWORD
)
