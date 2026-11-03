import { z } from "zod";

// O backend envia valores decimais como string ("585.73"); convertemos para number.
const num = z.union([z.number(), z.string()]).transform(Number);
const nnum = num.nullable();

export const balanceModeSchema = z.enum(["sync", "webhook", "polling"]);

export const partnerSchema = z.object({
  slug: z.string(),
  name: z.string(),
  providers: z.array(z.object({ slug: z.string(), name: z.string() })),
  capabilities: z.object({
    balance_mode: balanceModeSchema,
    requires_fee_table: z.boolean(),
    min_installments: z.number().int(),
    max_installments: z.number().int(),
    proposal: z.boolean().optional(),  // CLT: aceita digitação da proposta
  }),
});

export const meSchema = z.object({
  cpf_masked: z.string(),
  partners: z.array(z.object({
    slug: z.string(),
    name: z.string(),
    login_labels: z.object({ login: z.string(), senha: z.string() }),
    login_fields: z.array(z.object({ name: z.string(), label: z.string() })),
    connected: z.boolean(),
  })),
});

export const balanceStatusSchema = z.enum(["pending", "success", "fail"]);

export const balanceQueryCreatedSchema = z.object({ id: z.string(), status: balanceStatusSchema });

export const installmentSchema = z.object({ due_date: z.string(), amount: num });

export const balanceQuerySchema = z.object({
  id: z.string(),
  partner: z.string(),
  provider: z.string().nullable(),
  cpf_masked: z.string(),
  status: balanceStatusSchema,
  amount: nnum,
  installments: z.array(installmentSchema),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
});

export const feeTableSchema = z.object({
  id: z.string(),
  label: z.string(),
  monthly_rate: nnum,
  annual_rate: nnum,
  is_default: z.boolean(),
});

export const simulationSchema = z.object({
  id: z.string(),
  available_balance: nnum,
  emission_amount: nnum,
  iof: nnum,
  tc: nnum,
  cet: nnum,
  annual_cet: nnum,
  monthly_rate: nnum,
  total_balance: nnum,
  total_installments: z.number().int().nullable(),
  bank: z.string().nullish(),  // bancarizadora que aprovou
});

// --- Crédito Privado CLT ---

export const consultSchema = z.object({
  id: z.string(),
  partner: z.string(),
  provider: z.string().nullable(),
  cpf_masked: z.string(),
  status: balanceStatusSchema,
  available_margin: nnum,
  limits: z.object({
    installments_min: z.number().int(),
    installments_max: z.number().int(),
    value_min: nnum,
    value_max: nnum,
  }).nullable(),
  action_url: z.string().nullish(),  // pendente: link que o cliente precisa abrir (ex.: aceite do termo)
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
});

export const cltFeeTableSchema = feeTableSchema.extend({ installment_options: z.array(z.number().int()) });

export const cltSimulationSchema = z.object({
  id: z.string(),
  installments: z.number().int().nullable(),
  first_due_date: z.string().nullable(),
  installment_value: nnum,
  disbursed_amount: nnum,
  operation_amount: nnum,
  issue_amount: nnum,
  iof: nnum,
  cet: nnum,
  monthly_rate: nnum,
  bank: z.string().nullish(),  // bancarizadora que aprovou
});

export const apiErrorSchema = z.object({ error: z.object({ code: z.string(), message: z.string() }) });

export type Partner = z.infer<typeof partnerSchema>;
export type Me = z.infer<typeof meSchema>;
export type BalanceMode = z.infer<typeof balanceModeSchema>;
export type BalanceQuery = z.infer<typeof balanceQuerySchema>;
export type Installment = z.infer<typeof installmentSchema>;
export type FeeTable = z.infer<typeof feeTableSchema>;
export type Simulation = z.infer<typeof simulationSchema>;
export type Consult = z.infer<typeof consultSchema>;
export type CltFeeTable = z.infer<typeof cltFeeTableSchema>;
export type CltSimulation = z.infer<typeof cltSimulationSchema>;
