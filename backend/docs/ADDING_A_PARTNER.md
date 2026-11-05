# Adicionando um novo parceiro (banco)

Exemplo: parceiro `acme` com o produto CLT. Nada em `clt/` ou `core/` muda.

## 1. Criar a pasta

```
integrations/acme/
  __init__.py       # expõe PARTNER
  client.py         # HTTP + AcmeConfig.from_env(); logs via core.integration_log.record
  clt_adapter.py    # AcmeCltAdapter(CltAdapter) + mapeamento parceiro <-> tipos normalizados
  fake.py           # fake para os testes
```

`integrations/v8/` (webhook) e `integrations/hubcredito/` (polling) são as implementações de referência.

## 2. Implementar `CltAdapter`

Implemente em `integrations/acme/clt_adapter.py` todos os métodos de `integrations/base/clt.py` e declare
as capabilities:

```python
CAPABILITIES = PartnerCapabilities(
    products=frozenset({"clt"}),
    providers=(),                      # vazio se o parceiro não tem instituições internas
    balance_mode=BalanceMode.POLLING,  # SYNC, WEBHOOK ou POLLING
    requires_fee_table=True,
    min_installments=6,
    max_installments=24,
    consult_fields=frozenset({"name", "birth_date", "phone"}),  # opcional; padrão: todos de CONSULT_FIELDS
)
```

Regras do contrato:
- Devolva apenas tipos de `integrations/base/types.py`: dinheiro e taxas em `Decimal`, taxas em
  **percentual**, datas em `date` e provider em minúsculas.
- `start_consult`: em `SYNC`, devolve `success`/`fail`; nos demais modos, devolve `pending` com o `external_id`
  do parceiro (é ele que liga o webhook à consulta).
- `get_consult_result(external_id)`: obrigatório para `POLLING`. Não há task: cada
  `GET /api/clt/consults/<id>/` de uma consulta pendente chama o parceiro (o front já faz esse polling).
- Se o cliente precisar abrir um link (ex.: aceite do termo no parceiro), devolva-o em `ConsultResult.action_url`.
- `parse_webhook`: nunca levanta exceção para payload inesperado; devolve `WebhookEvent()` (ignorado).
- Qualquer erro do parceiro vira `PartnerError(ErrorCode.X, original="mensagem original")`. O código
  normalizado e a mensagem em português vão para o usuário; `original` vai só para o log.
- Provider fora de `capabilities.providers` → `PartnerError(ErrorCode.INVALID_REQUEST)`.
- `consult_fields`: os dados do cliente que `start_consult` usa. A página `/simular` mostra só esses campos e o
  backend exige só esses; os demais chegam vazios (`""`/`None`) no `ConsultRequest`.

Converta status HTTP e códigos/mensagens do parceiro para `ErrorCode` (`PARTNER_AUTH_ERROR`,
`PARTNER_UNAVAILABLE`, `CLIENT_NOT_AUTHORIZED`, `CREDIT_REJECTED`, `INVALID_REQUEST` ou `UNKNOWN`).
Veja `integrations/v8/mappers.py` (`error_from_response`, `code_from_message`).

## 3. Fake para os testes (`fake.py`)

Crie um fake com resultado determinístico e exponha `PARTNER` (o `PartnerInfo` real com os adaptadores
fake, via `dataclasses.replace`); os testes o injetam com `registry.overrides["acme"] = PARTNER`. Não há
chave no `.env` para ligar o fake. Se o parceiro usa webhook, entregue o webhook fake
com `core.webhooks.tasks.deliver_webhook.apply_async(args=["acme", "<evento>", payload], countdown=...)`
dentro de `transaction.on_commit`, para que ele percorra o pipeline real.

## 4. Registrar (`__init__.py` + settings)

```python
# integrations/acme/__init__.py
from integrations.base.registry import PartnerInfo

def build_clt_adapter():
    from .client import AcmeClient, AcmeConfig
    from .clt_adapter import AcmeCltAdapter
    return AcmeCltAdapter(AcmeClient(AcmeConfig.from_env()))

PARTNER = PartnerInfo(
    slug="acme",
    name="Acme Bank",
    adapters={"clt": build_clt_adapter},
    webhook_secret=lambda: ...,                   # ACME_WEBHOOK_SECRET (se houver webhook)
    webhook_events={"clt-consult": "clt"},        # evento da URL -> produto ({} se não houver webhook)
    register_webhook=...,                         # (evento, url), usado por partner_register_webhooks
    login=...,                                    # (login, senha, **extras) -> sessão; também usado por partner_check_auth
    login_fields={"client_id": "Client ID"},      # extras do login além de login/senha ({} se não houver)
)
```

> Não dê à fábrica o mesmo nome de um submódulo (ex.: `clt_adapter`). O `from .clt_adapter import …`
> sobrescreve o atributo do pacote.

Em `config/settings.py`, adicione a entrada abaixo e habilite o parceiro com `ENABLED_PARTNERS=v8,acme`:

```python
PARTNER_MODULES = {"v8": "integrations.v8", "acme": "integrations.acme"}
```

Com `login`, o parceiro aparece na tela "Bancos" do operador, com os campos `login_labels` e `login_fields`
(nome -> rótulo). O login salvo do operador (criptografado, `core/operators.py`) é usado pelo registry no primeiro uso
e de novo quando o adaptador levanta `PARTNER_AUTH_ERROR`. O token fica no cache sob a sessão do operador
(`"op:<id>"`); o adaptador a lê com `core.correlation.get_partner_session()`. Operador sem login no banco: o banco
fica fora de `/api/partners/`.
Veja `integrations/presenca/client.py`.

## 5. Variáveis de ambiente

Use o prefixo do parceiro (`ACME_API_BASE_URL`, `ACME_WEBHOOK_SECRET`…; credenciais não, são do operador) e documente-as no `.env.example`.

## 6. Rodar a suíte de contrato

```python
# tests/test_acme.py
import pytest
from integrations.base.clt_contract_tests import CltAdapterContract

class TestAcmeContract(CltAdapterContract):
    @pytest.fixture
    def adapter(self): ...    # adaptador real apontando para URLs mockadas com respx

    @pytest.fixture
    def harness(self, respx_mock): ...   # cpf, arrange, arrange_catalog, webhook

class TestAcmeFakeContract(CltAdapterContract):
    ...
```

Veja `tests/test_hubcredito.py` (harness com respx e harness do fake). Por fim, rode `.venv/bin/pytest`.

## Novo produto

Siga o CLT como modelo: interface em `integrations/base/clt.py` (`CltAdapter`) com suíte de contrato em
`integrations/base/clt_contract_tests.py`, app de domínio `clt/` (models, services, API) e
`"clt": build_clt_adapter` em `adapters` do `PartnerInfo` de cada parceiro que suporta o produto. Se houver
webhooks, mapeie o evento da URL para o produto em `webhook_events`, devolva o resultado normalizado em um
campo de `WebhookEvent` e adicione o handler a `PRODUCT_WEBHOOK_HANDLERS`.
`GET /api/partners/?product=<produto>` passa a listar esses parceiros automaticamente.
