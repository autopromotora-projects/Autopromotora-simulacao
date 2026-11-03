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

## Como funciona

- **BFF** (`app/api/[...path]/route.ts`): repassa ao Django somente as rotas do contrato (allowlist) e
  responde 404 para as demais. Se o backend estiver fora do ar, devolve 502 `BACKEND_UNAVAILABLE` no mesmo
  formato de erro.
- **Cliente tipado** (`lib/api`): valida toda resposta com Zod; valores decimais chegam como string e viram
  `number`. Erros viram `ApiError(code, message)`, e a `message` é exibida ao usuário. Falha de rede vira
  `NETWORK_ERROR`, com botão "Tentar novamente".
- **Página única** (`app/page.tsx` → `components/AllPartners.tsx`): escolha FGTS ou CLT; a consulta vai para
  todos os parceiros habilitados e cada instituição deles ao mesmo tempo. Cada banco vira uma linha
  (consultando / aprovado / não aprovado, com o motivo do parceiro) e a melhor oferta aparece no comprovante,
  com o banco aprovado. Antes, `components/OperatorGate.tsx` pede CPF + senha do operador e os logins dos bancos (cada um pode ser pulado;
a tela some quando todos já têm login e volta pelo botão "Bancos"). A sessão fica num cookie httpOnly do BFF.
  - **FGTS**: só o CPF. Onde há saldo, simula na hora com a tabela padrão e o máximo de parcelas do parceiro.
    Polling após 3s, backoff ×1,5 até 10s, timeout de 3 min (`lib/polling.ts`).
  - **CLT**: dados do cliente e aceite do termo uma vez (`CltConsentStep`; dispositivo via `lib/device.ts`).
    A margem é consultada em todos (polling desde 1s, timeout de 5 min); o link do termo de cada parceiro
    aparece na linha dele. Depois, valor (desejado ou da parcela) e prazo uma vez: "Simular em todos".
- **Nada é fixo por parceiro**: não há slug nem nome de banco no código; tudo vem das `capabilities`.
- **LGPD**: o CPF fica só no estado do formulário (nada de `localStorage`); depois da consulta, a tela usa
  apenas o `cpf_masked`.

### Diferenças em relação ao contrato original do pedido

O cliente segue o backend real deste repositório:
- `POST balance-queries` envia também `partner`.
- O erro da consulta vem em `error: {code, message}` (e não em `error_message`); é isso que permite escolher
  a orientação pelo código.
- `fee-tables` recebe `?partner=&provider=`.
