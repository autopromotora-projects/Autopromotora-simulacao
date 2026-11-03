import { z } from "zod";
import {
  apiErrorSchema, balanceQueryCreatedSchema, balanceQuerySchema, cltFeeTableSchema, cltSimulationSchema, consultSchema,
  feeTableSchema, meSchema, partnerSchema, simulationSchema,
} from "./schemas";

export class ApiError extends Error {
  constructor(public code: string, message: string, public status = 0) {
    super(message);
  }
}

async function request<T extends z.ZodType>(schema: T, path: string, body?: unknown): Promise<z.infer<T>> {
  let res: Response;
  try {
    res = await fetch(`${location.origin}/api/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("NETWORK_ERROR", "Não foi possível conectar. Verifique sua conexão e tente novamente.");
  }
  const json = await res.json().catch(() => null);
  if (!res.ok) {
    const parsed = apiErrorSchema.safeParse(json);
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

const ok = z.object({});

export const api = {
  login: (data: { cpf: string; password: string; create: boolean }) => request(ok, "auth/login", data),
  logout: () => request(ok, "auth/logout", {}),
  me: () => request(meSchema, "auth/me"),
  connectPartner: (slug: string, data: Record<string, string>) => request(ok, `auth/partners/${slug}`, data),
  listPartners: (product = "fgts") => request(z.array(partnerSchema), `partners?product=${product}`),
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
  getConsult: (id: string) => request(consultSchema, `clt/consults/${id}`),
  listCltFeeTables: (partner: string, provider: string | null) =>
    request(z.array(cltFeeTableSchema), `clt/fee-tables?${new URLSearchParams({ partner, provider: provider ?? "" })}`),
  simulateClt: (data: {
    consult_id: string;
    fee_table_id: string;
    installments: number;
    disbursed_amount: number | null;
    installment_value: number | null;
  }) => request(cltSimulationSchema, "clt/simulations", data),
  createProposal: (data: {
    simulation_id: string;
    phone: string;
    address: Record<string, string>;
    bank_account: Record<string, string>;
  }) => request(z.object({ id: z.string(), number: z.string() }), "clt/proposals", data),
};
