# API de integração — Simulações (Crédito Privado CLT)

Referência completa da API HTTP do backend Django. A collection Postman equivalente está em
[`simulacoes.postman_collection.json`](simulacoes.postman_collection.json) (importe no Postman: *File → Import*).

**Swagger UI** interativo em `GET /api/docs/` e schema OpenAPI 3 em `GET /api/schema/` (públicos; para "Try it out",
clique em *Authorize* e informe `X-Internal-Api-Key` e `X-Operator-Session`). O schema também importa no Postman.

- [Visão geral](#visão-geral)
- [Autenticação](#autenticação)
- [Convenções](#convenções)
- [Fluxo completo](#fluxo-completo)
- [Endpoints](#endpoints)
  - [Operador](#operador): login, logout, me
  - [Logins nos bancos](#logins-nos-bancos): salvar, testar
  - [Parceiros](#parceiros)
  - [CLT](#clt): consulta de margem, tabelas, simulação, proposta
  - [Webhooks de parceiros](#webhooks-de-parceiros)
- [Erros](#erros)
- [Parceiros disponíveis](#parceiros-disponíveis)

---

## Visão geral

| Item | Valor |
|---|---|
| Base URL (backend direto) | `http://localhost:8000/api` em dev; em produção, o host do backend |
| Base URL (via frontend/BFF) | `https://<frontend>/api` — o BFF injeta a API key e a sessão a partir do cookie |
| Formato | JSON (`Content-Type: application/json`) em requisições e respostas |
| Barra final | **obrigatória** no backend (`/api/clt/consults/`). O BFF do Next.js aceita sem barra |
| Produto suportado | `clt` (Crédito Privado CLT) |

Integrações servidor-a-servidor devem chamar o **backend direto**. O BFF (`frontend/app/api/[...path]/route.ts`)
existe para o navegador e só deixa passar as rotas desta documentação.

## Autenticação

Há duas camadas, ambas por header:

| Header | Obrigatório | Descrição |
|---|---|---|
| `X-Internal-Api-Key` | **sempre**, em toda rota `/api/` | chave do integrador (`sk_...`, ver abaixo). Ausente, errada ou revogada → `401 UNAUTHORIZED` |
| `X-Operator-Session` | em toda rota exceto `POST /auth/login/` | token devolvido por `POST /auth/login/`. Vale **12 h** (cache Redis). Ausente/expirado → `401 NOT_LOGGED_IN` |
| `X-Correlation-ID` | opcional | id de rastreio; se omitido, o backend gera um. Sempre devolvido no header da resposta e gravado nos logs (`IntegrationLog`) |

> Rotas de parceiros **sem login** (ex.: Presença) funcionam sem sessão nas rotas `/clt/*`, mas
> `GET /partners/` e `GET /auth/me/` exigem sessão. Na prática, sempre faça login primeiro.

### Chave de API do integrador

Cada integrador recebe a própria chave, gerada no servidor do backend:

```bash
python manage.py api_clients create <nome>   # mostra a chave UMA vez; guarde e envie ao integrador por canal seguro
python manage.py api_clients list            # nome, ativo/revogado, data de criação
python manage.py api_clients rotate <nome>   # gera chave nova; a anterior para na hora
python manage.py api_clients revoke <nome>   # desativa a chave
```

Em produção: `docker compose exec backend python manage.py api_clients create <nome>` (ou o console do container
no Portainer). Só o SHA-256 da chave fica no banco: chave perdida não se recupera, gere outra com `rotate`.
A `INTERNAL_API_KEY` do `.env` é a do frontend (BFF) e não deve ser entregue a terceiros.

**Limite de requisições**: cada chave de integrador pode fazer `API_CLIENT_RATE` requisições (padrão **120 por
minuto**, janela deslizante). Acima disso, a resposta é `429 RATE_LIMITED`, com o header `Retry-After` (segundos).
Para consultas de margem, faça polling a cada 2–3 s: assim cabem várias consultas em paralelo.

O integrador também precisa de um **operador** (`POST /auth/login/` com `create: true`) e de salvar nele os
próprios logins nos bancos (`POST /auth/partners/{slug}/`).

Os logins dos operadores nos bancos são salvos criptografados (Fernet, `CREDENTIALS_KEY`). O backend entra no banco
automaticamente com o login salvo no primeiro uso e quando o token do banco expira (um retry).

## Convenções

- **Valores monetários e taxas** são **strings decimais** (`"1500.00"`, `"1.800000"`). Nunca `float`.
- **Taxas** (`monthly_rate`, `annual_rate`, `cet`) estão em **percentual**: `"1.8"` = 1,8% a.m.
- **Datas**: ISO 8601 (`"1990-05-20"`).
- **CPF**: aceito com ou sem máscara; precisa ter dígitos verificadores válidos. Nas respostas sai mascarado
  (`cpf_masked`, ex.: `"123.***.***-09"`).
- **Celular**: DDD + número, 10 ou 11 dígitos, com ou sem máscara (`"(11) 98765-4321"` ou `"11987654321"`).
- **IDs** de consulta, simulação e proposta são UUID. `fee_table_id` é string opaca do parceiro.
- **Isolamento**: consultas, simulações e propostas pertencem ao operador que as criou. Outro operador recebe
  `404 NOT_FOUND` mesmo conhecendo o id, e a deduplicação de consultas `pending` é por operador.
- **LGPD**: nome, e-mail, telefone, endereço e conta bancária vão só ao parceiro; não são gravados.

## Fluxo completo

```
1. POST /auth/login/                     → session  (header X-Operator-Session daqui em diante)
2. POST /auth/partners/{slug}/           → salva o login do operador em cada banco (uma vez)
3. GET  /partners/?product=clt           → parceiros utilizáveis + capabilities
4. POST /clt/consults/                   → 202 {id, status:"pending"|"success"|"fail"}
5. GET  /clt/consults/{id}/  (polling)   → até status ≠ "pending"; lê available_margin e limits
6. GET  /clt/fee-tables/?partner=&provider=
7. POST /clt/simulations/                → 201 valores da operação
8. POST /clt/proposals/                  → 201 número da proposta (só parceiros com capabilities.proposal)
```

Recomendação de polling no passo 5: a cada 2–3 s, por até ~5 min. Uma consulta `pending` com mais de 15 min é
encerrada como `PARTNER_UNAVAILABLE` na próxima tentativa de criar outra para o mesmo CPF.

---

## Endpoints

Todos os exemplos assumem os headers:

```
X-Internal-Api-Key: <INTERNAL_API_KEY>
X-Operator-Session: <session>
Content-Type: application/json
```

### Operador

#### `POST /api/auth/login/`

Entra com CPF + senha do operador e devolve o token de sessão. **Não** exige `X-Operator-Session`.

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `cpf` | string (≤14) | sim | CPF do operador |
| `password` | string (≤128) | sim | senha (espaços não são removidos) |
| `create` | boolean | não (`false`) | `true` cria o operador se o CPF ainda não existir (senha ≥ 8 caracteres) |

```json
{ "cpf": "123.456.789-09", "password": "minha-senha-forte", "create": false }
```

**200**
```json
{ "session": "q1Zx...token-opaco...9f" }
```

| Erro | HTTP | Quando |
|---|---|---|
| `INVALID_REQUEST` | 400 | CPF inválido; senha < 8 caracteres na criação |
| `INVALID_LOGIN` | 401 | senha errada; ou 5 falhas seguidas → bloqueio de 15 min ("Muitas tentativas…") |
| `OPERATOR_NOT_FOUND` | 404 | CPF não cadastrado e `create=false` (primeiro acesso: reenviar com `create=true`) |

#### `POST /api/auth/logout/`

Invalida a sessão do header `X-Operator-Session`. Corpo vazio (`{}`). **200** `{}`.

#### `GET /api/auth/me/`

Operador da sessão e os bancos que pedem login, com o formulário de cada um.

**200**
```json
{
  "cpf_masked": "123.***.***-09",
  "partners": [
    {
      "slug": "v8",
      "name": "V8 Digital",
      "login_labels": { "login": "E-mail", "senha": "Senha" },
      "login_fields": [ { "name": "client_id", "label": "Client ID" } ],
      "connected": true
    }
  ]
}
```

- `login_labels`: rótulos dos campos `login` e `senha` para montar a tela.
- `login_fields`: campos **extras** obrigatórios no `POST /auth/partners/{slug}/`.
- `connected`: o operador já salvou login neste banco.

### Logins nos bancos

#### `POST /api/auth/partners/{slug}/`

Testa o login no banco e, se o banco aceitar, salva (criptografado) para o operador. Repetir sobrescreve.

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `login` | string (≤256) | sim | usuário / e-mail / client id (ver `login_labels`) |
| `senha` | string (≤256) | sim | senha / secret |
| *extras* | string (≤256) | conforme `login_fields` | ex.: `client_id` (V8), `typist_code` + `certificate_cpf` (C6), `operator_cpf` (Unno) |

```json
{ "login": "operador@empresa.com", "senha": "segredo", "client_id": "abc123" }
```

**200** `{}`

| Erro | HTTP | Quando |
|---|---|---|
| `INVALID_REQUEST` | 400 | campo obrigatório faltando |
| `PARTNER_NOT_AVAILABLE` | 400 | banco inexistente, desabilitado ou que não usa login |
| `PARTNER_AUTH_ERROR` | 502 | o banco recusou as credenciais (mensagem do banco quando disponível) |
| `PARTNER_UNAVAILABLE` | 503 | banco fora do ar / timeout |

#### `POST /api/auth/partners/{slug}/test/`

Entra no banco com o login **já salvo**, para detectar senha trocada ou usuário bloqueado antes de consultar.
Corpo vazio. **200** `{}`. Erros: `PARTNER_AUTH_ERROR` 502 (inclusive "Entre no <banco> para consultar neste
banco." quando não há login salvo), `PARTNER_UNAVAILABLE` 503, `PARTNER_NOT_AVAILABLE` 400.

### Parceiros

#### `GET /api/partners/?product=clt`

Parceiros habilitados para o produto que o operador pode usar: os sem login e os com login salvo (bancos que o
operador pulou ficam de fora).

| Query | Padrão | Descrição |
|---|---|---|
| `product` | `clt` | produto |

**200**
```json
[
  {
    "slug": "c6",
    "name": "C6 Bank",
    "providers": [],
    "capabilities": {
      "balance_mode": "polling",
      "requires_fee_table": true,
      "min_installments": 1,
      "max_installments": 48,
      "proposal": true,
      "consult_fields": ["birth_date", "name", "phone"]
    }
  }
]
```

| Capability | Significado |
|---|---|
| `providers` | instituições financeiras do parceiro. Se não vazio, `provider` é **obrigatório** na consulta; se vazio, não envie |
| `balance_mode` | `sync`: resultado já vem no `POST /consults/`. `webhook`: chega pelo webhook do parceiro (faça polling no GET). `polling`: cada `GET /consults/{id}/` consulta o parceiro |
| `requires_fee_table` | a simulação precisa de `fee_table_id` |
| `min_installments` / `max_installments` | faixa geral de prazos; a faixa real do cliente vem em `limits` da consulta |
| `proposal` | aceita `POST /clt/proposals/` |
| `consult_fields` | campos do cliente que o parceiro exige na consulta (`name`, `gender`, `birth_date`, `email`, `phone`) |

### CLT

#### `POST /api/clt/consults/`

Gera o termo de autorização, registra o aceite e inicia a consulta de margem do cliente no parceiro.

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `partner` | string | sim | slug do parceiro (`GET /partners/`) |
| `provider` | string\|null | se o parceiro tiver `providers` | slug da instituição (ex.: `qi` na V8). Case-insensitive |
| `cpf` | string | sim | CPF do cliente |
| `name` | string (≤200) | se em `consult_fields` | nome completo |
| `gender` | `"male"`\|`"female"` | se em `consult_fields` | sexo |
| `birth_date` | date | se em `consult_fields` | `YYYY-MM-DD` |
| `email` | string (e-mail) | se em `consult_fields` | |
| `phone` | string | se em `consult_fields` | DDD + número |
| `device` | object | sim | dispositivo onde o cliente aceitou o termo |
| `device.os` | string (≤100) | sim | ex.: `"Android 14"` |
| `device.model` | string (≤100) | sim | ex.: `"Galaxy S23"` |
| `device.name` | string (≤100) | sim | ex.: `"Chrome"` |
| `device.type` | `"mobile"`\|`"desktop"`\|`"tablet"` | sim | |
| `consent_accepted` | boolean | sim, `true` | o cliente aceitou o termo; `false` → 400 |

```json
{
  "partner": "v8",
  "provider": "qi",
  "cpf": "529.982.247-25",
  "name": "Maria da Silva",
  "gender": "female",
  "birth_date": "1990-05-20",
  "email": "maria@example.com",
  "phone": "(11) 98765-4321",
  "device": { "os": "Android 14", "model": "Galaxy S23", "name": "Chrome", "type": "mobile" },
  "consent_accepted": true
}
```

**202**
```json
{ "id": "3f1c2a9e-7b1d-4c55-9a43-2e0b8a1f6d10", "status": "pending" }
```

- **Deduplicação**: se o mesmo operador já tem consulta `pending` para o mesmo `partner` + `provider` + CPF, devolve **a mesma**.
- Falha do parceiro ao iniciar **não** vira erro HTTP: a consulta volta `202` com `status: "fail"` e o motivo em
  `GET /consults/{id}/` → `error`.
- Erros HTTP só para validação: `INVALID_REQUEST` 400 (CPF inválido, provider inválido/ausente, campo de
  `consult_fields` faltando — "Informe o nome, a data de nascimento do cliente."), `PARTNER_NOT_AVAILABLE` 400.

#### `GET /api/clt/consults/{id}/`

Estado da consulta. Em parceiros `polling`, cada chamada a uma consulta pendente avança o estado no parceiro.

**200 — pendente**
```json
{
  "id": "3f1c2a9e-7b1d-4c55-9a43-2e0b8a1f6d10",
  "partner": "prata",
  "provider": null,
  "cpf_masked": "529.***.***-25",
  "status": "pending",
  "available_margin": null,
  "limits": null,
  "action_url": "https://portal.parceiro.com/termo/abc",
  "error": null
}
```

**200 — sucesso**
```json
{
  "id": "3f1c2a9e-7b1d-4c55-9a43-2e0b8a1f6d10",
  "partner": "v8",
  "provider": "qi",
  "cpf_masked": "529.***.***-25",
  "status": "success",
  "available_margin": "850.00",
  "limits": { "installments_min": 6, "installments_max": 24, "value_min": "500.00", "value_max": "12000.00" },
  "action_url": null,
  "error": null
}
```

**200 — falha**
```json
{
  "id": "3f1c2a9e-7b1d-4c55-9a43-2e0b8a1f6d10",
  "partner": "v8",
  "provider": "qi",
  "cpf_masked": "529.***.***-25",
  "status": "fail",
  "available_margin": null,
  "limits": null,
  "action_url": null,
  "error": { "code": "INSUFFICIENT_BALANCE", "message": "O cliente não possui margem suficiente para a operação." }
}
```

| Campo | Descrição |
|---|---|
| `status` | `pending` → `success` \| `fail` (final; nunca volta) |
| `available_margin` | margem disponível (parcela máxima), string decimal |
| `limits` | faixa de prazo e valor liberado para o cliente; pode ser `null` mesmo em `success` |
| `action_url` | enquanto `pending`: link que **o cliente** precisa abrir (ex.: assinar termo no portal do banco) |
| `error.code` | ver [Erros](#erros): `CLIENT_NOT_AUTHORIZED`, `INSUFFICIENT_BALANCE`, `CREDIT_REJECTED`, `PARTNER_AUTH_ERROR`, `PARTNER_UNAVAILABLE`, `INVALID_REQUEST`, `UNKNOWN` |

Erros HTTP: `NOT_FOUND` 404 (id inexistente ou não-UUID).

#### `GET /api/clt/fee-tables/?partner={slug}&provider={slug}`

Tabelas de juros disponíveis no parceiro.

| Query | Obrigatório | Descrição |
|---|---|---|
| `partner` | sim | slug do parceiro |
| `provider` | se o parceiro tiver `providers` | slug da instituição |

**200**
```json
[
  {
    "id": "tabela-normal-24",
    "label": "Normal",
    "monthly_rate": "1.800000",
    "annual_rate": "23.870000",
    "is_default": true,
    "installment_options": [6, 12, 18, 24]
  }
]
```

`monthly_rate` e `annual_rate` podem ser `null`. `installment_options`: prazos aceitos pela tabela (vazio = sem restrição).
Erros: `PARTNER_NOT_AVAILABLE` 400, `INVALID_REQUEST` 400 (provider), `PARTNER_AUTH_ERROR` 502, `PARTNER_UNAVAILABLE` 503.

#### `POST /api/clt/simulations/`

Simula a operação a partir de uma consulta `success`. Informe **exatamente um** entre `disbursed_amount`
(valor que o cliente quer receber) e `installment_value` (valor da parcela).

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `consult_id` | UUID | sim | consulta com `status: "success"` |
| `fee_table_id` | string | sim | `id` de `GET /fee-tables/` |
| `installments` | int ≥ 1 | sim | precisa estar em `installment_options` da tabela **e** em `limits` da consulta |
| `disbursed_amount` | decimal (2 casas) ≥ 0.01 | um dos dois | valor líquido desejado |
| `installment_value` | decimal (2 casas) ≥ 0.01 | um dos dois | valor da parcela desejado |

```json
{ "consult_id": "3f1c2a9e-7b1d-4c55-9a43-2e0b8a1f6d10", "fee_table_id": "tabela-normal-24", "installments": 24, "disbursed_amount": "5000.00" }
```

**201**
```json
{
  "id": "8d0e6b52-2f7a-4f0e-b1a3-5c9d7e4a2b11",
  "partner": "v8",
  "provider": "qi",
  "installments": 24,
  "first_due_date": "2026-12-20",
  "bank": null,
  "installment_value": "265.40",
  "disbursed_amount": "5000.00",
  "operation_amount": "5320.15",
  "issue_amount": "6369.60",
  "iof": "120.15",
  "cet": "2.050000",
  "monthly_rate": "1.800000"
}
```

| Campo | Descrição |
|---|---|
| `installment_value` | valor de cada parcela |
| `disbursed_amount` | valor líquido creditado ao cliente |
| `operation_amount` | valor financiado (líquido + IOF/tarifas) |
| `issue_amount` | valor de face total (parcela × prazo) |
| `iof` | IOF da operação |
| `cet` | custo efetivo total, % a.m. |
| `monthly_rate` | taxa de juros, % a.m. |
| `bank` | banco da oferta, quando o parceiro é um agregador (ex.: Hub de Crédito, Unno) |

Qualquer campo de valor pode vir `null` se o parceiro não o informar.

| Erro | HTTP | Quando |
|---|---|---|
| `INVALID_REQUEST` | 400 | os dois valores ou nenhum; tabela inválida; "Prazo não disponível para a tabela escolhida."; "Informe entre X e Y parcelas." |
| `NOT_FOUND` | 404 | `consult_id` inexistente |
| `CONSULT_NOT_READY` | 409 | consulta não está `success` |
| `INSUFFICIENT_BALANCE`, `CREDIT_REJECTED`, `CLIENT_NOT_AUTHORIZED` | 422 | negado pelo parceiro |
| `PARTNER_AUTH_ERROR`, `UNKNOWN` | 502 | |
| `PARTNER_UNAVAILABLE` | 503 | |

#### `POST /api/clt/proposals/`

Digita a proposta no parceiro a partir de uma simulação. Só para parceiros com `capabilities.proposal = true`
(hoje: **C6 Bank**). Uma proposta por simulação.

| Campo | Tipo | Obrigatório | Descrição |
|---|---|---|---|
| `simulation_id` | UUID | sim | id de `POST /simulations/` |
| `phone` | string | sim | celular com DDD |
| `address.street` | string (≤200) | sim | logradouro |
| `address.number` | string (≤20) | sim | número |
| `address.zip_code` | string | sim | CEP `00000-000` ou `00000000` |
| `address.district` | string (≤100) | sim | bairro |
| `address.city` | string (≤100) | sim | cidade |
| `address.state` | string | sim | UF, 2 letras |
| `bank_account.account_type` | `"checking"`\|`"savings"`\|`"salary"` | sim | corrente, poupança, salário |
| `bank_account.bank` | string | sim | código COMPE, 1–4 dígitos (ex.: `"341"`) |
| `bank_account.branch` | string | sim | agência, 1–6 dígitos |
| `bank_account.branch_digit` | string (≤2) | não | dígito da agência |
| `bank_account.account` | string | sim | conta, 1–20 dígitos |
| `bank_account.account_digit` | string (≤2) | sim | dígito da conta |

```json
{
  "simulation_id": "8d0e6b52-2f7a-4f0e-b1a3-5c9d7e4a2b11",
  "phone": "11987654321",
  "address": { "street": "Rua das Flores", "number": "100", "zip_code": "01310-100", "district": "Bela Vista", "city": "São Paulo", "state": "SP" },
  "bank_account": { "account_type": "checking", "bank": "341", "branch": "1234", "branch_digit": "", "account": "56789", "account_digit": "0" }
}
```

**201**
```json
{ "id": "c2b7d1e0-91a4-4f6b-8e2d-7a3c5f0e9b44", "number": "123456789" }
```

`number` é o número da proposta no parceiro.

| Erro | HTTP | Quando |
|---|---|---|
| `INVALID_REQUEST` | 400 | validação de campos; "Este parceiro não aceita digitação de proposta pelo sistema." |
| `NOT_FOUND` | 404 | `simulation_id` inexistente |
| `PROPOSAL_EXISTS` | 409 | "Proposta já digitada: <número>." |
| `CREDIT_REJECTED`, … | 422 / 502 / 503 | erros do parceiro, como na simulação |

### Webhooks de parceiros

#### `POST /webhooks/{partner}/{event}/{secret}/`

Rota que **os parceiros** chamam (não use em integrações próprias). Fora de `/api/`: não exige API key nem sessão.

| Parte | Descrição |
|---|---|
| `partner` | slug (ex.: `v8`) |
| `event` | evento registrado no parceiro (V8: `clt-consult`) |
| `secret` | `<PARTNER>_WEBHOOK_SECRET` do `.env` (ex.: `V8_WEBHOOK_SECRET`) |

- Parceiro, evento ou segredo inválido → **404** (sem corpo JSON).
- Caso contrário → **200 imediato**; o corpo é gravado (mascarado no log) e processado de forma assíncrona (Celery).
- Idempotente: entregas repetidas (mesmo corpo) não são reprocessadas; webhook atrasado nunca sobrescreve resultado final.
- Registro na V8: `manage.py partner_register_webhooks v8 --base-url https://<host>`.

---

## Erros

Todo erro da API tem o mesmo formato, com mensagem em português pronta para exibir ao usuário:

```json
{ "error": { "code": "INVALID_REQUEST", "message": "cpf: CPF inválido." } }
```

Erros de validação de campo vêm como `"<campo>: <mensagem>"` (só o primeiro erro).

| Código | HTTP | Significado |
|---|---|---|
| `INVALID_REQUEST` | 400 | corpo/campos inválidos, JSON malformado, regra de negócio violada |
| `PARTNER_NOT_AVAILABLE` | 400 | parceiro inexistente ou desabilitado para o produto |
| `UNAUTHORIZED` | 401 | `X-Internal-Api-Key` ausente ou errada |
| `NOT_LOGGED_IN` | 401 | `X-Operator-Session` ausente ou expirada — refaça o login |
| `INVALID_LOGIN` | 401 | CPF/senha do operador inválidos ou bloqueio temporário |
| `NOT_FOUND` | 404 | recurso/rota inexistente |
| `OPERATOR_NOT_FOUND` | 404 | primeiro acesso do operador (use `create: true`) |
| `METHOD_NOT_ALLOWED` | 405 | método HTTP errado |
| `CONSULT_NOT_READY` | 409 | simulação de consulta que não está `success` |
| `PROPOSAL_EXISTS` | 409 | simulação já tem proposta |
| `CLIENT_NOT_AUTHORIZED` | 422 | cliente não autorizou a consulta na instituição |
| `INSUFFICIENT_BALANCE` | 422 | margem insuficiente |
| `CREDIT_REJECTED` | 422 | reprovado na análise de crédito |
| `PARTNER_AUTH_ERROR` | 502 | login do operador no banco recusado, expirado ou ausente |
| `UNKNOWN` | 502 / 500 | erro não mapeado do parceiro / erro interno |
| `RATE_LIMITED` | 429 | limite de requisições da chave excedido; aguarde `Retry-After` segundos |
| `PARTNER_UNAVAILABLE` | 503 | parceiro fora do ar, timeout, 5xx ou 429 — tente de novo em alguns minutos |
| `BACKEND_UNAVAILABLE` | 502 | (só no BFF) backend inacessível |

**Retry**: seguro em `RATE_LIMITED` (após `Retry-After`), `PARTNER_UNAVAILABLE` e `BACKEND_UNAVAILABLE`. `POST /consults/` é deduplicado; `POST /proposals/`
é protegido por `PROPOSAL_EXISTS`. Em `PARTNER_AUTH_ERROR`, o operador precisa salvar o login de novo.

## Parceiros disponíveis

Habilitados por `ENABLED_PARTNERS` no `.env` do backend. Confira sempre `GET /partners/` em tempo de execução.

| Slug | Nome | Login (`login` / `senha` + extras) | Providers | Modo | Prazos | Proposta | `consult_fields` |
|---|---|---|---|---|---|---|---|
| `v8` | V8 Digital | E-mail / Senha + `client_id` | `qi` (QI Tech) | webhook | 6–24 | não | — |
| `presenca` | Presença Bank | sem login | — | sync | 6–36 | não | — |
| `c6` | C6 Bank | Usuário / Senha + `typist_code`, `certificate_cpf` | — | polling | 1–48 | **sim** | name, birth_date, phone |
| `prata` | Banco Prata | E-mail / Senha | — | polling | 12–28 | não | — |
| `lotus` | Lotus Mais | E-mail / Senha | — | polling | 1–48 | não | name, birth_date, phone |
| `unno` | Unno | Client ID / Client Secret + `operator_cpf` | — | polling | 1–48 | não | — |
| `hubcredito` | Hub de Crédito | Usuário / Senha | — | polling | 1–48 | não | — |

Prazos são a faixa geral; vale a de `limits` na consulta e `installment_options` na tabela.
