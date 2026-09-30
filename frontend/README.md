# Frontend — Simulação Saque-Aniversário FGTS e Crédito Privado CLT

Next.js 16 (App Router) + TypeScript + Tailwind 4 + React Hook Form + Zod. Consome o backend Django
(`../backend`). O navegador **nunca** fala com o Django nem com os bancos.

```
navegador ──► /api/* (Route Handler do Next, injeta X-Internal-Api-Key) ──► Django ──► V8 / outros parceiros
```

## Setup

```bash
cp .env.example .env.local
npm install
npm run dev            # http://localhost:3000
npm test               # Vitest + Testing Library + MSW
npm run build && npm start
```

### Variáveis de ambiente (somente servidor, sem `NEXT_PUBLIC_`)

| Variável | Descrição |
|---|---|
| `BACKEND_URL` | URL do Django, ex.: `http://localhost:8000` |
| `INTERNAL_API_KEY` | igual ao `INTERNAL_API_KEY` do backend; enviada no header `X-Internal-Api-Key` |

### Testando com o backend em modo fake

No backend (veja `../backend/README.md`), com `V8_USE_FAKE=true`:

```bash
docker compose up -d && .venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver                 # porta 8000
.venv/bin/celery -A config worker -l info            # entrega o webhook fake (~3s)
```

No modo fake, o resultado da consulta depende do 1º dígito do CPF:

| CPF | Resultado |
|---|---|
| `529.982.247-25` | sucesso com 7 parcelas |
| `900.000.001-75` | falha `CLIENT_NOT_AUTHORIZED`: mostra o passo a passo do app FGTS |
| `800.000.001-67` | falha `INSUFFICIENT_BALANCE` |
| `700.000.001-59` | falha `PARTNER_UNAVAILABLE` |

## Como funciona

- **BFF** (`app/api/[...path]/route.ts`): repassa ao Django somente as rotas do contrato (allowlist) e
  responde 404 para as demais. Se o backend estiver fora do ar, devolve 502 `BACKEND_UNAVAILABLE` no mesmo
  formato de erro.
- **Cliente tipado** (`lib/api`): valida toda resposta com Zod; valores decimais chegam como string e viram
  `number`. Erros viram `ApiError(code, message)`, e a `message` é exibida ao usuário. Falha de rede vira
  `NETWORK_ERROR`, com botão "Tentar novamente".
- **Wizard** (`components/FgtsWizard.tsx`):
  1. **Consulta**: parceiros e providers vêm de `GET /api/partners?product=fgts`. O CPF tem máscara e
     validação de dígito verificador.
  2. **Aguardando saldo**: polling do `GET` após 3s, com backoff ×1,5 até 10s e timeout de 3 min
     (`lib/polling.ts`). O status é anunciado por `aria-live`. Em falha, a orientação é escolhida pelo
     `error.code` (`lib/guidance.ts`) e há o botão "Consultar novamente" (refresh). Quando a consulta volta
     resolvida na hora (`balance_mode: "sync"`), este passo é pulado.
  3. **Simulação**: mostra o saldo e as parcelas, todas marcadas por padrão, entre `min_installments` e
     `max_installments`. A tabela de taxa (pré-selecionada a `is_default`) só aparece se
     `requires_fee_table`. O valor desejado é opcional (vazio = 0). Dá para re-simular sem refazer a consulta.
- **Wizard CLT** (`components/CltWizard.tsx`, página `/clt`):
  1. **Autorização do cliente** (`CltConsentStep`): nome, CPF, nascimento, sexo, celular e e-mail, o texto
     do termo de autorização (Dataprev) preenchido com nome/CPF e o aceite obrigatório. Os dados do
     dispositivo vão junto (`lib/device.ts`). Parceiro/instituição só aparecem se houver mais de um.
  2. **Consultando margem**: mesmo `pollUntil`, começando em 1s, com timeout de 5 min (a Dataprev demora).
  3. **Simulação** (`CltSimulationStep`): mostra a margem e a faixa do cliente. O prazo é o cruzamento de
     `installment_options` da tabela com `limits` da consulta. Simula por valor desejado **ou** por valor da
     parcela.
- **Nada é fixo por parceiro**: não há slug nem nome de banco no código; tudo vem das `capabilities`.
- **LGPD**: o CPF fica só no estado do formulário (nada de `localStorage`); depois da consulta, a tela usa
  apenas o `cpf_masked`.

### Diferenças em relação ao contrato original do pedido

O cliente segue o backend real deste repositório:
- `POST balance-queries` envia também `partner`.
- O erro da consulta vem em `error: {code, message}` (e não em `error_message`); é isso que permite escolher
  a orientação pelo código.
- `fee-tables` recebe `?partner=&provider=`.
