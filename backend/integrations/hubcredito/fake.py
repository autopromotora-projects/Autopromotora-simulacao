"""Fake só para os testes: o adaptador real falando com um cliente em memória.

CLT:  9 -> cliente não elegível (fail); 8 -> sem ofertas na simulação.  7 -> Hub indisponível.
Login: qualquer um; senha "errada" é recusada.
"""

import uuid
from datetime import date
from decimal import Decimal

from django.core.cache import cache

from core.correlation import partner_session_for_login
from integrations.base.errors import ErrorCode, PartnerError

from .client import HubCreditoClient, session_key

MARGIN = Decimal("2000")
CLT_TABLES = [(9500, 1, 6, Decimal("5.71")), (9501, 7, 12, Decimal("4.78")), (9502, 13, 18, Decimal("3.9")),
              (9503, 19, 24, Decimal("3.5"))]


def clt_offers(installments: int, valor: Decimal) -> list[dict]:
    """Formato de POST /Clt/simular: uma oferta por tabela (o prazo pedido na tabela que o contém, senão o maior)."""
    out = []
    for table_id, low, high, rate in CLT_TABLES:
        n, r = installments if low <= installments <= high else high, rate / 100
        factor = (1 - (1 + r) ** -n) / r
        parcela = (valor / factor if valor else MARGIN).quantize(Decimal("0.01"))
        liberado = (parcela * factor).quantize(Decimal("0.01"))
        out.append({
            "tabelaFinanciamento": {"id": table_id, "descricao": f"Tabela CLT ({low} a {high})", "tipoOperacaoId": 27,
                                    "ativo": True},
            "valorMargem": liberado, "idCotacao": "fake-cotacao", "simulacaoId": str(table_id),
            "opcaoProposta": {
                "idProposta": str(uuid.uuid5(uuid.NAMESPACE_OID, f"{table_id}-{n}-{valor}")),
                "dataDeVencimento": f"{date.today().year + 1}-01-28T00:00:00Z",
                "valorDesembolsoTotal": liberado, "valorSeguro": 0, "valorDesembolsoTrabalhador": liberado,
                "valorParcela": parcela, "numeroParcelas": n, "taxaJuros": rate, "comSeguro": False,
                "cet": 0, "cetAnual": 0, "valorEmprestimoTotal": 0,
            },
        })
    return out


def fake_login(login: str, password: str) -> str:
    if password == "errada":
        raise PartnerError(ErrorCode.PARTNER_AUTH_ERROR, original="fake",
                           message="Usuário ou senha da Hub de Crédito inválidos.")
    session = partner_session_for_login()
    cache.set(session_key(session), {"token": "fake-token", "loja_id": 2701, "lojista_id": 8382}, 3600)
    return session


class FakeHubCreditoClient(HubCreditoClient):
    def request(self, operation, method, path, *, json=None, params=None):
        self.session()  # sem login: mesma mensagem de sessão expirada do cliente real
        json = json or {}
        # O id da pré-simulação fake é o próprio CPF.
        cpf = str(json.get("cpfCliente") or json.get("cpf") or path.rsplit("/", 1)[1].zfill(11))
        if cpf.startswith("7"):
            raise PartnerError(ErrorCode.PARTNER_UNAVAILABLE, original="fake: indisponível")
        if path == "/presimulacao":
            return {"id": int(cpf), "cpf": cpf, "idStatus": 0, "status": "Pendente"}
        if path.startswith("/presimulacao/"):
            return {"id": int(cpf), "cpf": cpf, "idStatus": 2 if cpf.startswith("9") else 6, "requerVinculo": True,
                    "vinculos": [{"vinculoId": "fake-cotacao", "matricula": "MAT456", "elegivel": True,
                                  "tipoInscricao": 1, "numeroInscricao": "12.345.678/0001-90",
                                  "nomeEmpregador": "Empresa Fake LTDA"}]}
        if path == "/Clt/simular":
            return [] if cpf.startswith("8") else clt_offers(json["numeroParcelas"], Decimal(str(json["valor"])))
        raise PartnerError(ErrorCode.INVALID_REQUEST, original=f"fake: rota desconhecida {method} {path}")
