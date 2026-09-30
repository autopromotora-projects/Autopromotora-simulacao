# Backend de crédito consignado — multi-parceiro

Django 5.2 + DRF + Celery/Redis + PostgreSQL. Simulação do **Saque Aniversário FGTS** e do **Crédito Privado
CLT** via V8 Digital. A arquitetura comporta novos parceiros (bancos) e produtos sem refatoração. Veja
[docs/ADDING_A_PARTNER.md](docs/ADDING_A_PARTNER.md).

## Setup

```bash
cp .env.example .env                 # V8_USE_FAKE=true já vem ligado
docker compose up -d                 # Postgres 16 + Redis 7 (POSTGRES_PORT=5433 se a 5432 estiver ocupada)
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver                 # API
.venv/bin/celery -A config worker -l info            # webhooks, polling e webhooks fake
```

Testes (SQLite em memória, nenhuma chamada real a parceiro):

```bash
.venv/bin/pytest
TEST_DATABASE_URL=postgres://simulacoes:simulacoes@localhost:5432/simulacoes .venv/bin/pytest   # contra o Postgres
```

## Variáveis de ambiente

Todas estão em `.env.example`. Segredos ficam **somente** no `.env`.

| Variável | Uso |
|---|---|
| `DATABASE_URL`, `REDIS_URL` | Postgres e Redis (cache do token + broker do Celery) |
| `INTERNAL_API_KEY` | exigida no header `X-Internal-Api-Key` em toda rota `/api/` |
| `ENABLED_PARTNERS` | parceiros habilitados, separados por vírgula (`v8`) |
| `BALANCE_POLLING_*` | backoff do polling para parceiros sem webhook |
| `V8_*` | opções da V8, com prefixo por parceiro (`V8_AUTH_URL`, `V8_API_BASE_URL`, `V8_WEBHOOK_SECRET`, `V8_USE_FAKE`, `V8_PROVIDER_UPPERCASE`…). Não há credencial da V8 no `.env`: cada usuário digita e-mail, senha, client ID e audience na página, e os comandos `partner_check_auth` e `partner_register_webhooks` pedem os mesmos dados no terminal |

## Modo fake

`V8_USE_FAKE=true` simula o fluxo inteiro sem rede: saldo/margem, tabelas, simulação e o **webhook**. O
webhook fake é entregue pelo worker após `V8_FAKE_WEBHOOK_DELAY_SECONDS` e percorre o mesmo pipeline dos
webhooks reais (IntegrationLog → inbox → task → adaptador → domínio). O resultado depende do 1º dígito do CPF:

| 1º dígito | FGTS | CLT |
|---|---|---|
| `9` (ex.: `900.000.001-75`) | falha `CLIENT_NOT_AUTHORIZED` | reprovado: `CREDIT_REJECTED` |
| `8` (ex.: `800.000.001-67`) | falha `INSUFFICIENT_BALANCE` | consulta de margem `FAILED`: `UNKNOWN` |
| `7` (ex.: `700.000.001-59`) | `PARTNER_UNAVAILABLE` ao iniciar | `PARTNER_UNAVAILABLE` ao iniciar |
| outros (ex.: `529.982.247-25`) | sucesso com 7 parcelas | margem R$ 350,00, de 6 a 24 parcelas |

## Webhooks em desenvolvimento (ngrok)

```bash
ngrok http 8000
.venv/bin/python manage.py partner_check_auth v8
.venv/bin/python manage.py partner_register_webhooks v8 --base-url https://<id>.ngrok-free.app
```

Isso registra na V8:
- `https://<id>.ngrok-free.app/webhooks/v8/balance/<V8_WEBHOOK_SECRET>/` via `POST /user/webhook/balance` (FGTS);
- `https://<id>.ngrok-free.app/webhooks/v8/clt-consult/<V8_WEBHOOK_SECRET>/` via
  `POST /user/webhook/private-consignment/consult` (margem CLT).

A V8 valida a URL com um POST, que respondemos com 200.

Rota genérica: `POST /webhooks/<partner>/<event>/<secret>/`
- Parceiro, evento ou segredo inválido: **404**.
- Caso contrário: responde **200 imediatamente**, grava o `IntegrationLog` (mascarado) e o `InboundWebhook`
  (inbox), e processa numa task Celery.
- Idempotência: o hash do corpo é único por parceiro, então entregas repetidas não são reprocessadas. Além
  disso, só consultas `pending` são atualizadas, e um webhook atrasado nunca sobrescreve um resultado final.

## API interna

Toda rota exige o header `X-Internal-Api-Key`. Erros sempre vêm no formato
`{"error": {"code", "message"}}`, com a mensagem em português, pronta para exibir.
Valores monetários e taxas são strings decimais; taxas estão em **percentual**.

| Método e rota | Corpo / query | Resposta |
|---|---|---|
| `GET /api/partners/?product=fgts` | | `[{slug, name, providers:[{slug,name}], capabilities:{balance_mode, requires_fee_table, min_installments, max_installments}}]` |
| `POST /api/fgts/balance-queries/` | `{partner, provider?, cpf}` | `202 {id, status}`. Deduplica consultas `pending` para o mesmo partner+provider+cpf |
| `GET /api/fgts/balance-queries/{id}/` | | `{id, partner, provider, cpf_masked, status, amount, installments:[{due_date, amount}], error:{code,message}\|null}` |
| `POST /api/fgts/balance-queries/{id}/refresh/` | | `202 {id, status}`. Limpa o cache de saldo no parceiro e refaz a consulta no mesmo registro |
| `GET /api/fgts/fee-tables/?partner=&provider=` | | `[{id, label, monthly_rate, annual_rate, is_default}]` (somente tabelas ativas) |
| `POST /api/fgts/simulations/` | `{balance_query_id, fee_table_id?, target_amount, installments:[{due_date, amount}]}` | `201 {id, partner, provider, available_balance, emission_amount, iof, tc, cet, annual_cet, monthly_rate, total_balance, total_installments}` |

Fluxo no front: `POST balance-queries` → fazer polling em `GET balance-queries/{id}` até `success`/`fail` →
`GET fee-tables` → `POST simulations`. Sem `fee_table_id`, é usada a tabela padrão (ou a primeira ativa).

**Crédito Privado CLT** (`?product=clt` em `/api/partners/`):

| Método e rota | Corpo / query | Resposta |
|---|---|---|
| `POST /api/clt/consults/` | `{partner, provider?, cpf, name, gender:"male"\|"female", birth_date, email, phone, device:{os, model, name, type:"mobile"\|"desktop"\|"tablet"}, consent_accepted:true}` | `202 {id, status}`. Gera o termo, registra o aceite e inicia a consulta de margem. Deduplica `pending` (as com mais de 15 min são encerradas como `PARTNER_UNAVAILABLE`) |
| `GET /api/clt/consults/{id}/` | | `{id, partner, provider, cpf_masked, status, available_margin, limits:{installments_min, installments_max, value_min, value_max}\|null, error}` |
| `GET /api/clt/fee-tables/?partner=&provider=` | | `[{id, label, monthly_rate, annual_rate, is_default, installment_options:[int]}]` |
| `POST /api/clt/simulations/` | `{consult_id, fee_table_id, installments, disbursed_amount?, installment_value?}` (exatamente um dos dois valores) | `201 {id, partner, provider, installments, first_due_date, installment_value, disbursed_amount, operation_amount, issue_amount, iof, cet, monthly_rate}` |

`phone` é DDD + número (com ou sem máscara). O prazo precisa estar em `installment_options` da tabela e na
faixa `limits` do cliente. Nome, e-mail e telefone vão só para o parceiro; não são gravados.

Códigos de erro:

| Código | HTTP | Quando |
|---|---|---|
| `INVALID_REQUEST` | 400 | CPF inválido, provider inválido, nº de parcelas fora de min/max, tabela inválida |
| `PARTNER_NOT_AVAILABLE` | 400 | parceiro inexistente/desabilitado para o produto |
| `UNAUTHORIZED` | 401 | header `X-Internal-Api-Key` ausente/errado |
| `NOT_FOUND` | 404 | id inexistente |
| `BALANCE_QUERY_NOT_READY`, `CONSULT_NOT_READY` | 409 | simulação com consulta (saldo FGTS / margem CLT) que não está `success` |
| `CLIENT_NOT_AUTHORIZED`, `INSUFFICIENT_BALANCE`, `CREDIT_REJECTED` | 422 | negados pelo parceiro (também aparecem em `error` da consulta) |
| `PARTNER_AUTH_ERROR`, `UNKNOWN` | 502 | credenciais do parceiro / erro não mapeado |
| `PARTNER_UNAVAILABLE` | 503 | timeout, 5xx, 429 |

## Arquitetura

```
integrations/base/   tipos normalizados, FgtsAdapter/CltAdapter (ABC), erros, registry, contract_tests,
                     clt_contract_tests
integrations/v8/     auth, client, mappers, webhooks, fgts_adapter, clt_adapter, fake; __init__.py expõe PARTNER
fgts/                models, services (orquestração), API, tasks (polling)
clt/                 models, services (orquestração), API
core/                IntegrationLog, InboundWebhook, CPF, mascaramento, API key, formato de erro,
                     pipeline de webhooks, management commands
```

- O domínio (`fgts/`, `clt/`, `core/`) só importa `integrations.base`; um teste (`tests/test_architecture.py`)
  garante isso. Os parceiros são carregados de forma preguiçosa pelo registry (`settings.PARTNER_MODULES`).
- Modos de saldo (`capabilities.balance_mode`): `sync` grava o resultado na hora; `webhook` espera o evento;
  `polling` agenda `poll_balance_query` com backoff exponencial (`BALANCE_POLLING_*`) e falha com
  `PARTNER_UNAVAILABLE` ao esgotar as tentativas.
- Token: cache com chave por parceiro (`partner:v8:access_token`), renovado 5 min antes de expirar. Em 401,
  o token é invalidado e há **um** retry.
- LGPD: CPF e tokens são mascarados no `IntegrationLog` e em todo log Python (filtro no handler raiz). O CPF
  completo existe apenas em `BalanceQuery.cpf`, `MarginConsult.cpf` e `InboundWebhook.payload`, onde é
  necessário para operar.
- CLT: o webhook de margem é ligado à consulta pelo `consultId` da V8. Se ele chegar antes de gravarmos esse
  id, o handler levanta e o `process_webhook` tenta de novo com backoff.

### Pontos a confirmar com a V8 (`# VERIFICAR COM V8` no código)

1. Host da autenticação: `api.v8digital.com` × `bff.v8sistema.com` → `V8_AUTH_URL`.
2. Caixa do provider: `BMS` × `bms`; além disso, a lista diverge entre as páginas (`GIROTECH` × `qi`/`cartos`)
   → `V8_PROVIDER_UPPERCASE` e `CAPABILITIES` em `fgts_adapter.py`.
3. Resposta do `POST /fgts/balance`: `null` × `{"solicitacao_id"}`. Ambos são aceitos; o `balanceId` usado
   na simulação vem do webhook.
4. Unidades: `monthly_interest_rates` vem em % e `annual_interest_fees` em fração; `cet`/`annualCet` parecem
   frações e `tax` parece a taxa mensal em %.
5. Número máximo de parcelas (hoje, 10).

CLT (docs.v8sistema.com, seção Crédito Privado CLT; várias delas também estão no FAQ da V8 como pendentes):

6. `provider` do termo: a doc o lista dentro de `signerPhone`; enviamos no nível raiz, como `"QI"`.
7. Simulação: a doc mostra `disbursed_amount` e `installment_face_value` juntos; enviamos só o informado.
8. Valor líquido ao cliente: `disbursed_issue_amount` × `disbursement_option.final_disbursement_amount`
   (FAQ 7). Usamos o primeiro e caímos no segundo.
9. Unidades: `monthly_interest_rate` (tabela e simulação) e `cet` assumidos em % (1.8 = 1,8% a.m.).
10. Prazo máximo do produto (hoje, 24 em `CAPABILITIES`; a faixa real vem em `simulationLimit`).
11. Não usamos o pré-cálculo de parcelas (`/simulation/pre-calculate-installments`): a doc aponta outro host e
    não documenta a resposta.
12. Segurança do webhook (FAQ 5): hoje, como no FGTS, só o segredo na URL.
