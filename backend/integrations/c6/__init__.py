"""Parceiro C6 Bank (Consignado Trabalhador). Os imports ficam dentro das fábricas: nada do C6 é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _client():
    from .client import C6Client, C6Config

    return C6Client(C6Config.from_env())


def build_clt_adapter():
    from .clt_adapter import C6CltAdapter

    return C6CltAdapter(_client())


def login(login: str, password: str, typist_code: str, certificate_cpf: str) -> str:
    return _client().login(login, password, typist_code, certificate_cpf)


PARTNER = PartnerInfo(
    slug="c6",
    name="C6 Bank",
    adapters={"clt": build_clt_adapter},
    login=login,
    login_labels=("Usuário", "Senha"),
    # Vão na inclusão da proposta (codigo_origem_6 e numero_cpf_certificado).
    login_fields={"typist_code": "Código do digitador", "certificate_cpf": "CPF do certificado no corban"},
)
