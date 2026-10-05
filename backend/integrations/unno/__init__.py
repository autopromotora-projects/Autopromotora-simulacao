"""Parceiro Unno (FGTS e CLT). Os imports ficam dentro das fábricas: nada do Unno é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import UnnoClient, UnnoConfig

    return UnnoClient(UnnoConfig.from_env())


def build_fgts_adapter():
    from .fgts_adapter import UnnoFgtsAdapter

    return UnnoFgtsAdapter(_client())


def build_clt_adapter():
    from .clt_adapter import UnnoCltAdapter

    return UnnoCltAdapter(_client())


def login(login: str, password: str, operator_cpf: str) -> str:
    return _client().login(login, password, operator_cpf)


def logout() -> None:
    from .client import logout as end_session

    end_session()


PARTNER = PartnerInfo(
    slug="unno",
    name="Unno",
    adapters={"fgts": build_fgts_adapter, "clt": build_clt_adapter},
    # api-key do portal Unno (Configurações > Integrações > API keys), scopes proposals:write e users:read.
    login=login,
    login_labels=("Client ID", "Client Secret"),
    login_fields={"operator_cpf": "CPF do operador no Unno"},
    logout=logout,
)
