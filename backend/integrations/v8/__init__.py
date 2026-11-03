"""Parceiro V8 Digital. Os imports ficam dentro das fábricas: nada da V8 é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _config():
    from .client import V8Config

    return V8Config.from_env()


def build_fgts_adapter():
    from .client import V8Client
    from .fgts_adapter import V8FgtsAdapter

    return V8FgtsAdapter(V8Client(_config()))


def build_clt_adapter():
    from .client import V8Client
    from .clt_adapter import V8CltAdapter

    return V8CltAdapter(V8Client(_config()))


# Evento da nossa URL de webhook -> rota de registro na V8 (POST /user/webhook/<rota>).
WEBHOOK_PATHS = {"balance": "balance", "clt-consult": "private-consignment/consult"}


def register_webhook(event: str, url: str) -> None:
    build_fgts_adapter().register_webhook(WEBHOOK_PATHS[event], url)


def login(username: str, password: str, client_id: str, audience: str) -> str:
    from .auth import V8Auth

    return V8Auth(_config()).login(username, password, client_id, audience)


PARTNER = PartnerInfo(
    slug="v8",
    name="V8 Digital",
    adapters={"fgts": build_fgts_adapter, "clt": build_clt_adapter},
    webhook_secret=lambda: _config().webhook_secret,
    webhook_events={"balance": "fgts", "clt-consult": "clt"},
    register_webhook=register_webhook,
    login=login,  # credenciais no .env: V8_LOGIN (e-mail), V8_PASSWORD, V8_CLIENT_ID e V8_AUDIENCE
    login_fields=("client_id", "audience"),
)
