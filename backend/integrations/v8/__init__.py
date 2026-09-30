"""Parceiro V8 Digital. Os imports ficam dentro das fábricas: nada da V8 é carregado sem uso."""

from integrations.base.registry import PartnerInfo


def _config():
    from .client import V8Config

    return V8Config.from_env()


def build_fgts_adapter():
    config = _config()
    if config.use_fake:
        from .fake import FakeV8FgtsAdapter

        return FakeV8FgtsAdapter(config)
    from .client import V8Client
    from .fgts_adapter import V8FgtsAdapter

    return V8FgtsAdapter(V8Client(config))


def build_clt_adapter():
    config = _config()
    if config.use_fake:
        from .fake import FakeV8CltAdapter

        return FakeV8CltAdapter(config)
    from .client import V8Client
    from .clt_adapter import V8CltAdapter

    return V8CltAdapter(V8Client(config))


# Evento da nossa URL de webhook -> rota de registro na V8 (POST /user/webhook/<rota>).
WEBHOOK_PATHS = {"balance": "balance", "clt-consult": "private-consignment/consult"}


def register_webhook(event: str, url: str) -> None:
    build_fgts_adapter().register_webhook(WEBHOOK_PATHS[event], url)


def login(username: str, password: str, client_id: str, audience: str) -> str:
    config = _config()
    if config.use_fake:
        from .fake import fake_login

        return fake_login(username, password)
    from .auth import V8Auth

    return V8Auth(config).login(username, password, client_id, audience)


def logout() -> None:
    from .auth import logout as end_session

    end_session()


PARTNER = PartnerInfo(
    slug="v8",
    name="V8 Digital",
    adapters={"fgts": build_fgts_adapter, "clt": build_clt_adapter},
    webhook_secret=lambda: _config().webhook_secret,
    webhook_events={"balance": "fgts", "clt-consult": "clt"},
    register_webhook=register_webhook,
    login=login,  # credenciais digitadas pelo usuário (página ou terminal); nada fixo no .env
    login_fields={"client_id": "Client ID", "audience": "Audience"},
    logout=logout,
)
