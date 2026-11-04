"""Parceiro Lotus Mais (CLT). Os imports ficam dentro das fábricas: nada da Lotus é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import LotusClient, LotusConfig

    return LotusClient(LotusConfig.from_env())


def build_clt_adapter():
    from .clt_adapter import LotusCltAdapter

    return LotusCltAdapter(_client())


def login(email: str, password: str) -> str:
    return _client().login(email, password)


PARTNER = PartnerInfo(
    slug="lotus",
    name="Lotus Mais",
    adapters={"clt": build_clt_adapter},
    login=login,
    login_labels=("E-mail", "Senha"),
)
