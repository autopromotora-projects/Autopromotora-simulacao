import { z } from "zod";
import {
  apiErrorSchema, balanceQueryCreatedSchema, balanceQuerySchema, cltFeeTableSchema, cltSimulationSchema, consultSchema,
  feeTableSchema, partnerSchema, simulationSchema,
} from "./schemas";

export class ApiError extends Error {
  constructor(public code: string, message: string, public status = 0) {
    super(message);
  }
}

// Sessão dos parceiros que exigem login na página (ex.: V8, Presença). Um só id opaco guarda o token de cada
// parceiro no backend; LOGINS_KEY lista em quais o usuário entrou. Fica no sessionStorage: some ao fechar a aba.
const SESSION_KEY = "partner-session";
const LOGINS_KEY = "partner-logins";
export const AUTH_ERROR = "PARTNER_AUTH_ERROR";

function read(key: string): string {
  try { return sessionStorage.getItem(key) ?? ""; } catch { return ""; }
}

export function getPartnerSession(): string {
  return read(SESSION_KEY);
}

/** Parceiros com login ativo, separados por vírgula (string para servir de snapshot ao useSyncExternalStore). */
export function getPartnerLogins(): string {
  return getPartnerSession() && read(LOGINS_KEY);
}

export function isLoggedIn(partner: string): boolean {
  return getPartnerLogins().split(",").includes(partner);
}

/** Entrou em `partner` com a sessão `value`; `value` null esquece a sessão (ou só o parceiro, se informado). */
export function setPartnerSession(value: string | null, partner?: string) {
  const others = getPartnerLogins().split(",").filter((p) => p && p !== partner);
  const logins = value ? [...others, ...(partner ? [partner] : [])] : partner ? others : [];
  try {
    if (value) sessionStorage.setItem(SESSION_KEY, value);
    if (logins.length) sessionStorage.setItem(LOGINS_KEY, logins.join(","));
    else { sessionStorage.removeItem(SESSION_KEY); sessionStorage.removeItem(LOGINS_KEY); }
  } catch { /* storage bloqueado: segue sem persistir */ }
  window.dispatchEvent(new Event(SESSION_KEY));
}

/** Para useSyncExternalStore: avisa quem mostra o estado da sessão (menu) quando ela muda. */
export function subscribePartnerSession(onChange: () => void) {
  window.addEventListener(SESSION_KEY, onChange);
  return () => window.removeEventListener(SESSION_KEY, onChange);
}

async function request<T extends z.ZodType>(schema: T, path: string, body?: unknown): Promise<z.infer<T>> {
  let res: Response;
  try {
    res = await fetch(`${location.origin}/api/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json", "X-Partner-Session": getPartnerSession() },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("NETWORK_ERROR", "Não foi possível conectar. Verifique sua conexão e tente novamente.");
  }
  const json = await res.json().catch(() => null);
  if (!res.ok) {
    const parsed = apiErrorSchema.safeParse(json);
    if (parsed.success && parsed.data.error.code === AUTH_ERROR) setPartnerSession(null);
    throw parsed.success
      ? new ApiError(parsed.data.error.code, parsed.data.error.message, res.status)
      : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente.", res.status);
  }
  const parsed = schema.safeParse(json);
  if (!parsed.success) {
    throw new ApiError("INVALID_RESPONSE", "Recebemos uma resposta inesperada. Tente novamente.", res.status);
  }
  return parsed.data;
}

export const api = {
  listPartners: (product = "fgts") => request(z.array(partnerSchema), `partners?product=${product}`),
  partnerLogin: async (partner: string, fields: Record<string, string>) => {
    const { session } = await request(z.object({ session: z.string() }), `partners/${partner}/login`, fields);
    setPartnerSession(session, partner);
  },
  partnerLogout: async (partner: string) => {
    try {
      await request(z.object({}), `partners/${partner}/logout`, {});
    } finally {
      setPartnerSession(null, partner);  // mesmo se o backend falhar, o navegador esquece o login
    }
  },
  createBalanceQuery: (data: { partner: string; provider: string | null; cpf: string }) =>
    request(balanceQueryCreatedSchema, "fgts/balance-queries", data),
  getBalanceQuery: (id: string) => request(balanceQuerySchema, `fgts/balance-queries/${id}`),
  refreshBalanceQuery: (id: string) => request(balanceQueryCreatedSchema, `fgts/balance-queries/${id}/refresh`, {}),
  listFeeTables: (partner: string, provider: string | null) =>
    request(z.array(feeTableSchema), `fgts/fee-tables?${new URLSearchParams({ partner, provider: provider ?? "" })}`),
  simulate: (data: {
    balance_query_id: string;
    fee_table_id: string | null;
    target_amount: number;
    installments: { due_date: string; amount: number }[];
  }) => request(simulationSchema, "fgts/simulations", data),

  createConsult: (data: {
    partner: string;
    provider: string | null;
    cpf: string;
    name: string;
    gender: "male" | "female";
    birth_date: string;
    email: string;
    phone: string;
    device: { os: string; model: string; name: string; type: "mobile" | "desktop" | "tablet" };
    consent_accepted: boolean;
  }) => request(balanceQueryCreatedSchema, "clt/consults", data),
  getConsult: async (id: string) => {
    const consult = await request(consultSchema, `clt/consults/${id}`);
    if (consult.error?.code === AUTH_ERROR) setPartnerSession(null);  // próxima consulta pede login de novo
    return consult;
  },
  listCltFeeTables: (partner: string, provider: string | null) =>
    request(z.array(cltFeeTableSchema), `clt/fee-tables?${new URLSearchParams({ partner, provider: provider ?? "" })}`),
  simulateClt: (data: {
    consult_id: string;
    fee_table_id: string;
    installments: number;
    disbursed_amount: number | null;
    installment_value: number | null;
  }) => request(cltSimulationSchema, "clt/simulations", data),
};
