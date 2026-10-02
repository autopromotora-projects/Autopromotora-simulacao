"""Fake só para os testes (registry.overrides["presenca"] = PARTNER): o adaptador real falando com um cliente em memória.

CPF que começa com 9 -> sem vínculo ativo (fail); com 7 -> Presença indisponível. Login: qualquer um; senha
"errada" é recusada.
"""

import uuid
from dataclasses import replace
from decimal import Decimal

from integrations.base.errors import ErrorCode, PartnerError

from django.core.cache import cache

from core.correlation import get_partner_session, partner_session_for_login

from . import PARTNER as PRESENCA_PARTNER
from .client import SESSION_EXPIRED, PresencaConfig, error_from_response, session_key

MONTHLY_RATE = Decimal("0.0452")
PRAZOS = (6, 12, 18, 24, 36)


def offers(valor_parcela: Decimal) -> list[dict]:
    """Formato da resposta de POST /v6/operacoes/simulacao/disponiveis (Price, sem IOF)."""
    return [{
        "id": 9900 + n, "nome": f"Privado CLT {n}x", "prazo": n, "taxaJuros": MONTHLY_RATE * 100,
        "valorLiberado": (valor_parcela * (1 - (1 + MONTHLY_RATE) ** -n) / MONTHLY_RATE).quantize(Decimal("0.01")),
        "tipoCredito": {"name": "Novo", "id": 1}, "type": "credito-privado-v2",
        "valorParcela": valor_parcela, "taxaSeguro": 0, "valorSeguro": 0, "teste": True,
    } for n in PRAZOS]


def fake_login(login: str, password: str) -> str:
    if password == "errada":
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="fake", message="Login ou senha da Presença inválidos.")
    session = partner_session_for_login()
    cache.set(session_key(session), "fake-jwt", 3600)
    return session


class FakePresencaClient:
    def __init__(self, config):
        self.config = config

    def request(self, operation, method, path, *, json=None, headers=None):
        if not cache.get(session_key(get_partner_session())):
            raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="sem sessão", message=SESSION_EXPIRED)
        cpf = str((json or {}).get("cpf") or (json or {}).get("tomador", {}).get("cpf") or "")
        if cpf.startswith("7"):
            raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original="fake: indisponível")
        if path == "/consultas/termo-inss":
            return {"autorizacaoId": str(uuid.uuid4()), "shortUrl": "https://sign.presen.ca/fake"}
        if path.startswith("/consultas/termo-inss/"):
            return {}
        if path.endswith("/consultar-vinculos"):
            if cpf.startswith("9"):
                raise error_from_response(400, {"message": "fake: sem vínculo", "code": "VINCULO_NAO_ENCONTRADO"})
            return {"id": [{"matricula": "431", "numeroInscricaoEmpregador": "12345678", "elegivel": True, "cpf": cpf}]}
        if path.endswith("/consultar-margem"):
            return {"valorMargemDisponivel": Decimal("1578.24"), "valorMargemBase": Decimal("1924.42"),
                    "registroEmpregaticio": json["matricula"], "cnpjEmpregador": json["cnpj"],
                    "dataAdmissao": "2013-05-17", "dataNascimento": "1990-01-31", "nomeMae": "MAE FAKE", "sexo": "M"}
        if path == "/v6/operacoes/simulacao/disponiveis":
            return offers(Decimal(str(json["proposta"]["valorParcela"])))
        raise PartnerError(ErrorCode.INVALID_REQUEST, original=f"fake: rota desconhecida {method} {path}")


def _adapter():
    from .clt_adapter import PresencaCltAdapter

    return PresencaCltAdapter(FakePresencaClient(PresencaConfig()))


PARTNER = replace(PRESENCA_PARTNER, adapters={"clt": _adapter}, login=fake_login)
