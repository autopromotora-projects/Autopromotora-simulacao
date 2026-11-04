"""Parceiro Banco Prata (CLT). Os imports ficam dentro das fábricas: nada da Prata é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import PrataClient, PrataConfig

    return PrataClient(PrataConfig.from_env())


def build_clt_adapter():
    from .clt_adapter import PrataCltAdapter

    return PrataCltAdapter(_client())


def login(email: str, password: str) -> str:
    return _client().login(email, password)


PARTNER = PartnerInfo(
    slug="prata",
    name="Banco Prata",
    adapters={"clt": build_clt_adapter},
    login=login,
    login_labels=("E-mail", "Senha"),
)
