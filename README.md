# Simulações — crédito consignado multi-parceiro

Plataforma de simulação de crédito integrada a vários bancos/parceiros. Hoje ela cobre, via V8 Digital, a
**simulação do Saque-Aniversário FGTS** (`/`) e a **simulação do Crédito Privado CLT** (`/clt`). A
arquitetura já está preparada para novos parceiros e produtos.

```
navegador ──► frontend (Next.js) ──► /api/* BFF ──X-Internal-Api-Key──► backend (Django) ──► V8 / outros parceiros
                                                                             ▲
                                                          webhooks ──────────┘
```

| Pasta | Stack | Documentação |
|---|---|---|
| [`backend/`](backend/) | Django 5.2, DRF, Celery + Redis, PostgreSQL, httpx | [backend/README.md](backend/README.md) · [Adicionar um parceiro](backend/docs/ADDING_A_PARTNER.md) |
| [`frontend/`](frontend/) | Next.js 16, TypeScript, Tailwind, React Hook Form, Zod | [frontend/README.md](frontend/README.md) |

## Rodando tudo localmente (modo fake, sem credenciais da V8)

Pré-requisitos: Python 3.12, Node 20+ e Docker. Depois do setup abaixo, `./dev.sh` sobe tudo de uma vez.

```bash
# 1. Backend
cd backend
cp .env.example .env                      # V8_USE_FAKE=true; defina INTERNAL_API_KEY
docker compose up -d                      # Postgres + Redis (POSTGRES_PORT=5433 se a 5432 estiver ocupada)
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver                  # terminal 1 — :8000
.venv/bin/celery -A config worker -l info             # terminal 2 — webhooks e polling

# 2. Frontend
cd ../frontend
cp .env.example .env.local                # BACKEND_URL=http://localhost:8000 e a mesma INTERNAL_API_KEY
npm install
npm run dev                               # terminal 3 — http://localhost:3000
```

No modo fake, o login da V8, da Presença e da Hub de Crédito aceita qualquer usuário; a senha `errada` é recusada.

CPFs para testar no modo fake:

| CPF | FGTS | CLT |
|---|---|---|
| `529.982.247-25` | sucesso (7 parcelas) | margem de R$ 350,00, de 6 a 24 parcelas |
| `900.000.001-75` | cliente não autorizou a instituição no app FGTS | reprovado na análise de crédito |
| `800.000.001-67` | saldo insuficiente | falha na consulta de margem |
| `700.000.001-59` | parceiro indisponível | parceiro indisponível |

## Deploy (GitHub Actions → Portainer)

A cada push na `main`, `.github/workflows/ci.yml` roda os testes, publica as imagens no GHCR
(`ghcr.io/<dono>/simulacoes-{backend,frontend}:<commit>`) e atualiza a stack do Portainer com o
`deploy/docker-compose.yml` do repositório e `TAG=<commit>`. Pull requests só rodam os testes.

Configuração única:

1. Primeiro push na `main` (o job de deploy falha até o passo 3; as imagens já ficam no GHCR).
2. No Portainer: **Registries** → adicione `ghcr.io` com seu usuário do GitHub e um token com `read:packages`.
   Depois **Stacks → Add stack → Web editor**, cole `deploy/docker-compose.yml` e preencha as variáveis `${...}`
   (`REGISTRY=ghcr.io/<dono em minúsculas>`, `TAG=latest`, senhas e chaves). Anote o id da stack (URL da página).
3. No GitHub: **Settings → Environments → production** com os secrets `PORTAINER_URL`,
   `PORTAINER_API_KEY` (Portainer → My account → Access tokens) e `PORTAINER_STACK_ID`.
   Portainer com certificado autoassinado: crie a variável (não secret) `PORTAINER_INSECURE=true` no mesmo
   environment. É provisório: a chave da API trafega sem verificação de TLS; troque por um certificado válido.
4. Registre os webhooks da V8 pelo console do container `backend`:
   `python manage.py partner_register_webhooks v8 --base-url https://<domínio-do-backend>`.

Rollback: re-execute o workflow de um commit anterior (Actions → Re-run jobs).

## Testes

```bash
cd backend && .venv/bin/pytest            # contract tests dos adaptadores, auth, webhooks, API
cd frontend && npm test                   # CPF, regra de parcelas, polling (MSW)
```

Nenhum teste faz chamada real a parceiro.

## Fluxo FGTS

1. O front lista os parceiros e suas `capabilities` (`GET /api/partners/?product=fgts`).
2. `POST /api/fgts/balance-queries/`: o backend inicia a consulta de saldo no parceiro.
3. O resultado chega de uma de três formas: por webhook (V8), por polling via Celery, ou na hora (modo
   síncrono). Enquanto isso, o front consulta `GET /api/fgts/balance-queries/{id}/`.
4. Com o saldo em mãos, o front lista as tabelas de taxa e envia `POST /api/fgts/simulations/`.

## Fluxo CLT

1. O operador preenche os dados do cliente e marca que o cliente aceitou o termo de autorização
   (Dataprev). `POST /api/clt/consults/` gera o termo na V8, registra o aceite (com os dados do dispositivo)
   e inicia a consulta de margem.
2. A margem e a faixa de prazos/valores chegam pelo webhook `private.consignment.consult.updated`. Enquanto
   isso, o front consulta `GET /api/clt/consults/{id}/`.
3. O front lista as tabelas (`GET /api/clt/fee-tables/`), mostra só os prazos aceitos pela tabela **e** pela
   faixa do cliente, e simula por valor desejado ou por valor da parcela (`POST /api/clt/simulations/`).

Proposta/contratação (FGTS e CLT) ainda não fazem parte do projeto.

O contrato completo da API e os códigos de erro estão no [README do backend](backend/README.md#api-interna).

## Princípios

- **Isolamento de parceiros**: o domínio só conhece interfaces e tipos normalizados (`integrations/base`).
  Cada banco vive em `backend/integrations/<parceiro>/` e passa por uma suíte de contrato.
- **Nada fixo por parceiro no front**: o que varia (providers, tabela de taxa, limites de parcelas, modo de
  consulta) vem das `capabilities`. As orientações ao usuário são escolhidas pelo `error.code` normalizado.
- **Segurança e LGPD**: o navegador nunca chama o Django nem os bancos. Os segredos ficam só em `.env`, e
  CPFs e tokens são mascarados nos logs.

## Pendências com a V8

A documentação da V8 tem inconsistências isoladas no adaptador e marcadas com `# VERIFICAR COM V8`: host da
autenticação, maiúsculas/minúsculas do provider, resposta do POST de saldo, unidades das taxas e número
máximo de parcelas. A lista completa está no [README do backend](backend/README.md) (seção "Pontos a confirmar com a V8").
