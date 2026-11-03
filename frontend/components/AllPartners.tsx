"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { Consult, Partner } from "@/lib/api/schemas";
import { isValidCpf, maskCpf, onlyDigits } from "@/lib/cpf";
import { brl, dateBR, pct } from "@/lib/format";
import { pollUntil, PollTimeoutError } from "@/lib/polling";
import { CltConsentStep, type ConsultBase } from "./CltConsentStep";
import { CltProposalForm } from "./CltProposalForm";
import { Button, ErrorAlert, fieldErrorClass, inputClass, labelClass, Notice, Receipt } from "./ui";

/** Um alvo da consulta: parceiro + instituição (cada instituição é um banco que pode aprovar). */
interface Target { key: string; partner: Partner; provider: string | null; label: string }

/** Um alvo por instituição de cada parceiro (ou o parceiro, quando ele não tem instituições). */
const targetsFor = (partners: Partner[]) => partners.flatMap((p): Target[] => p.providers.length
  ? p.providers.map((pr) => ({ key: `${p.slug}:${pr.slug}`, partner: p, provider: pr.slug, label: `${p.name} · ${pr.name}` }))
  : [{ key: p.slug, partner: p, provider: null, label: p.name }]);

interface Offer { amount: number | null; bank: string; caption?: string; rows: [string, string][] }
interface Row {
  key: string;
  label: string;
  state: "pending" | "ready" | "approved" | "rejected";  // ready: margem aprovada, falta simular (CLT)
  note?: string;
  actionUrl?: string | null;
  offer?: Offer;
  simulationId?: string;  // CLT: simulação que aceita digitação da proposta
}
type Patch = (p: Partial<Row>) => void;

const errorText = (e: unknown) => e instanceof PollTimeoutError ? "O parceiro não respondeu a tempo."
  : e instanceof ApiError ? e.message : "Ocorreu um erro inesperado.";

/** Linhas de resultado por alvo. `run` executa um job por item em paralelo; erro vira "recusado" na linha. */
function useRows() {
  const [rows, setRows] = useState<Row[]>([]);
  const abort = useRef(new AbortController());
  useEffect(() => {
    abort.current = new AbortController();
    return () => abort.current.abort();
  }, []);

  const run = useCallback(<T extends { key: string }>(items: T[], job: (item: T, set: Patch, signal: AbortSignal) => Promise<void>) => {
    const { signal } = abort.current;
    return Promise.all(items.map((item) => {
      // Depois de "Nova consulta" (abort), respostas atrasadas não mexem nas linhas novas.
      const set: Patch = (p) => { if (!signal.aborted) setRows((rs) => rs.map((r) => (r.key === item.key ? { ...r, ...p } : r))); };
      return job(item, set, signal).catch((e) => set({ state: "rejected", note: errorText(e), actionUrl: null, offer: undefined }));
    }));
  }, []);

  const reset = useCallback(() => {
    abort.current.abort();
    abort.current = new AbortController();
    setRows([]);
  }, []);

  return { rows, setRows, run, reset };
}

const STATE: Record<Row["state"], [string, string]> = {
  pending: ["Consultando…", "text-muted"],
  ready: ["Margem aprovada", "text-note"],
  approved: ["Aprovado", "font-semibold text-note"],
  rejected: ["Não aprovado", "text-alert"],
};

function Results({ rows }: { rows: Row[] }) {
  const approved = rows.filter((r) => r.offer).sort((a, b) => (b.offer!.amount ?? 0) - (a.offer!.amount ?? 0));
  const best = approved[0]?.offer;
  const pending = rows.some((r) => r.state === "pending");
  const none = !pending && !approved.length && !rows.some((r) => r.state === "ready");

  return (
    <div className="space-y-6">
      <div aria-live="polite" role="status">
        {pending && <Notice tone="wait">Consultando todos os parceiros. Os resultados aparecem conforme cada banco responde.</Notice>}
        {none && <ErrorAlert message="Nenhum banco aprovou para este cliente." />}
      </div>

      {best && (
        <Receipt title={`Melhor oferta · ${best.bank}`} amount={brl(best.amount)} caption={best.caption}
          rows={[["Banco aprovado", best.bank], ...best.rows]} />
      )}

      <section aria-labelledby="by-bank">
        <h3 id="by-bank" className={labelClass}>Resultado por banco</h3>
        <ul className="mt-2 divide-y divide-line rounded-md border border-line">
          {rows.map((r) => {
            const [text, tone] = STATE[r.state];
            return (
              <li key={r.key} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-3">
                <span className="font-medium">{r.offer?.bank && r.offer.bank !== r.label ? `${r.label} · ${r.offer.bank}` : r.label}</span>
                <span className={`text-sm tabular-nums ${tone}`}>{r.offer ? `${text} · ${brl(r.offer.amount)}` : text}</span>
                {r.note && <p className="w-full text-sm text-muted">{r.note}</p>}
                {r.actionUrl && (
                  <p className="w-full text-sm">
                    O cliente precisa aceitar o termo em{" "}
                    <a href={r.actionUrl} target="_blank" rel="noreferrer" className="font-medium underline">{r.actionUrl}</a>
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

const NO_TARGETS = new ApiError("NO_PARTNERS", "Nenhum parceiro habilitado para este produto.");

// --- FGTS ----------------------------------------------------------------------------------------

export function AllFgtsWizard() {
  const [partners, setPartners] = useState<Partner[] | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reload, setReload] = useState(0);
  const [cpf, setCpf] = useState("");
  const [error, setError] = useState("");
  const { rows, setRows, run, reset } = useRows();

  useEffect(() => { api.listPartners("fgts").then(setPartners, setLoadError); }, [reload]);

  function start(e: FormEvent) {
    e.preventDefault();
    if (!isValidCpf(cpf)) return setError("CPF inválido. Confira os números digitados.");
    const targets = targetsFor(partners!);
    if (!targets.length) return setError(NO_TARGETS.message);
    setError("");
    setRows(targets.map((t) => ({ key: t.key, label: t.label, state: "pending" })));
    void run(targets, async (t, set, signal) => {
      const created = await api.createBalanceQuery({ partner: t.partner.slug, provider: t.provider, cpf: onlyDigits(cpf) });
      const q = created.status === "pending"
        ? await pollUntil(() => api.getBalanceQuery(created.id), (x) => x.status !== "pending", { signal })
        : await api.getBalanceQuery(created.id);
      if (q.status === "fail") return set({ state: "rejected", note: q.error?.message ?? "Sem saldo disponível." });

      // Simula o máximo: todas as parcelas que o parceiro aceita, tabela padrão, sem valor alvo.
      const { requires_fee_table, min_installments: min, max_installments: max } = t.partner.capabilities;
      const selected = q.installments.slice(0, max);
      if (selected.length < min) {
        return set({ state: "rejected", note: `Saldo FGTS ${brl(q.amount)}, mas são necessárias ${min} parcelas.` });
      }
      let tableId: string | null = null;
      if (requires_fee_table) {
        const tables = await api.listFeeTables(t.partner.slug, t.provider);
        tableId = (tables.find((x) => x.is_default) ?? tables[0])?.id ?? null;
      }
      const s = await api.simulate({
        balance_query_id: q.id, fee_table_id: tableId, target_amount: 0,
        installments: selected,
      });
      set({
        state: "approved", note: `Saldo FGTS ${brl(q.amount)}`,
        offer: {
          amount: s.available_balance, bank: s.bank ?? t.label,
          rows: [
            ["Parceiro", t.label],
            ["Valor total bloqueado", brl(s.total_balance)],
            ["Valor de emissão", brl(s.emission_amount)],
            ["IOF", brl(s.iof)],
            ["Tarifa de cadastro", brl(s.tc)],
            ["Taxa mensal", pct(s.monthly_rate)],
            ["CET mensal", pct(s.cet)],
            ["CET anual", pct(s.annual_cet)],
            ["Parcelas", String(s.total_installments ?? "—")],
          ],
        },
      });
    });
  }

  if (loadError) return <ErrorAlert message={loadError.message} onRetry={() => { setLoadError(null); setReload((n) => n + 1); }} />;
  if (!partners) return <p role="status" className="text-muted">Carregando parceiros…</p>;
  if (rows.length) {
    return (
      <div className="space-y-6">
        <Results rows={rows} />
        <Button variant="secondary" onClick={reset}>Nova consulta</Button>
      </div>
    );
  }

  return (
    <form onSubmit={start} noValidate className="space-y-5">
      <div>
        <label htmlFor="cpf" className={labelClass}>CPF do cliente</label>
        <input id="cpf" inputMode="numeric" autoComplete="off" placeholder="000.000.000-00" className={inputClass}
          value={cpf} onChange={(e) => setCpf(maskCpf(e.target.value))}
          aria-invalid={!!error} aria-describedby={error ? "cpf-error" : undefined} />
        {error && <p id="cpf-error" className={fieldErrorClass}>{error}</p>}
      </div>
      <Button type="submit" className="w-full sm:w-auto">Consultar em todos os parceiros</Button>
    </form>
  );
}

// --- Crédito CLT ---------------------------------------------------------------------------------

type AmountMode = "disbursed_amount" | "installment_value";

export function AllCltWizard() {
  const consults = useRef(new Map<string, { target: Target; consult: Consult }>());
  const [phone, setPhone] = useState("");
  const [installments, setInstallments] = useState("24");
  const [mode, setMode] = useState<AmountMode>("disbursed_amount");
  const [amount, setAmount] = useState("");
  const [simulating, setSimulating] = useState(false);
  const { rows, setRows, run, reset } = useRows();

  async function start(base: ConsultBase, partners: Partner[]) {
    const targets = targetsFor(partners);
    if (!targets.length) throw NO_TARGETS;
    consults.current.clear();
    setPhone(base.phone);
    setRows(targets.map((t) => ({ key: t.key, label: t.label, state: "pending", note: "Consultando margem na Dataprev…" })));
    void run(targets, async (t, set, signal) => {
      const created = await api.createConsult({ ...base, partner: t.partner.slug, provider: t.provider });
      // A consulta na Dataprev pode levar alguns minutos: espera até 5 min.
      const c = await pollUntil(() => api.getConsult(created.id), (x) => { set({ actionUrl: x.action_url ?? null }); return x.status !== "pending"; },
        { signal, initialDelayMs: 1000, timeoutMs: 300000 });
      if (c.status === "fail") return set({ state: "rejected", note: c.error?.message ?? "Sem margem.", actionUrl: null });
      consults.current.set(t.key, { target: t, consult: c });
      set({ state: "ready", note: `Margem disponível ${brl(c.available_margin)}`, actionUrl: null });
    });
  }

  // "1.500,50" (pt-BR) ou "1500.50": com vírgula, os pontos são milhar.
  const value = Number(amount.includes(",") ? amount.replace(/\./g, "").replace(",", ".") : amount) || 0;
  const term = Number(installments) || 0;

  async function simulate() {
    setSimulating(true);
    await run([...consults.current].map(([key, v]) => ({ key, ...v })), async ({ target: t, consult: c }, set) => {
      set({ state: "ready", offer: undefined, simulationId: undefined, note: "Simulando…" });
      const tables = await api.listCltFeeTables(c.partner, c.provider);
      const table = tables.find((x) => x.is_default) ?? tables[0];
      if (!table) throw new ApiError("NO_TABLE", "Sem tabela de juros disponível.");
      const s = await api.simulateClt({
        consult_id: c.id, fee_table_id: table.id, installments: term,
        disbursed_amount: mode === "disbursed_amount" ? value : null,
        installment_value: mode === "installment_value" ? value : null,
      });
      set({
        state: "approved", note: `Margem disponível ${brl(c.available_margin)}`,
        simulationId: t.partner.capabilities.proposal ? s.id : undefined,
        offer: {
          amount: s.disbursed_amount, bank: s.bank ?? t.label,
          caption: `${s.installments ?? term}× de ${brl(s.installment_value)}`,
          rows: [
            ["Parceiro", t.label],
            ["Total a pagar", brl(s.operation_amount)],
            ["Valor de emissão", brl(s.issue_amount)],
            ["IOF", brl(s.iof)],
            ["Taxa mensal", pct(s.monthly_rate)],
            ["CET mensal", pct(s.cet)],
            ["1º vencimento", s.first_due_date ? dateBR(s.first_due_date) : "—"],
          ],
        },
      });
    });
    setSimulating(false);
  }

  if (!rows.length) return <CltConsentStep onSubmit={start} />;
  const canSimulate = rows.some((r) => r.state === "ready" || r.state === "approved") && term > 0 && value > 0;

  return (
    <div className="space-y-6">
      <Results rows={rows} />

      {rows.map((r) => r.simulationId && (
        <CltProposalForm key={r.simulationId} simulationId={r.simulationId} bank={r.offer?.bank ?? r.label} phone={phone} />
      ))}

      <fieldset className="space-y-4">
        <legend className={labelClass}>Simular nos bancos com margem aprovada</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {([["disbursed_amount", "Valor desejado"], ["installment_value", "Valor da parcela"]] as const).map(([m, label]) => (
            <label key={m} className="flex min-h-11 cursor-pointer items-center gap-2">
              <input type="radio" name="mode" className="size-5 accent-note" checked={mode === m} onChange={() => setMode(m)} />
              {label}
            </label>
          ))}
        </div>
        <div className="grid gap-5 sm:grid-cols-2">
          <div>
            <label htmlFor="amount" className={labelClass}>{mode === "disbursed_amount" ? "Valor desejado" : "Valor da parcela"}</label>
            <input id="amount" inputMode="decimal" placeholder="0,00" className={inputClass}
              value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d,.]/g, ""))} />
          </div>
          <div>
            <label htmlFor="installments" className={labelClass}>Prazo (parcelas)</label>
            <input id="installments" inputMode="numeric" className={inputClass} aria-describedby="installments-hint"
              value={installments} onChange={(e) => setInstallments(onlyDigits(e.target.value).slice(0, 3))} />
          </div>
        </div>
        <p id="installments-hint" className="text-sm text-muted">
          Banco que não oferecer esse prazo aparece como não aprovado, com os prazos que aceita.
        </p>
      </fieldset>

      <div className="flex flex-col gap-3 sm:flex-row">
        <Button onClick={simulate} disabled={simulating || !canSimulate}>{simulating ? "Simulando…" : "Simular em todos"}</Button>
        <Button variant="secondary" onClick={reset}>Nova consulta</Button>
      </div>
    </div>
  );
}

// --- Página principal ------------------------------------------------------------------------------

const PRODUCTS = [
  { slug: "fgts", label: "Saque-Aniversário FGTS", Wizard: AllFgtsWizard },
  { slug: "clt", label: "Crédito CLT", Wizard: AllCltWizard },
] as const;

/** Escolha do produto; trocar reinicia a consulta (cada produto tem o próprio wizard). */
export function AllPartners() {
  const [product, setProduct] = useState<(typeof PRODUCTS)[number]["slug"]>("fgts");
  const { Wizard } = PRODUCTS.find((p) => p.slug === product)!;
  return (
    <div className="space-y-6">
      <div role="radiogroup" aria-label="Produto" className="grid grid-cols-2 gap-2 rounded-md border border-line bg-panel p-1">
        {PRODUCTS.map((p) => (
          <button key={p.slug} type="button" role="radio" aria-checked={product === p.slug} onClick={() => setProduct(p.slug)}
            className={`min-h-11 rounded px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-note ${product === p.slug
              ? "bg-paper text-note shadow-sm" : "text-muted hover:text-ink"}`}>
            {p.label}
          </button>
        ))}
      </div>
      <Wizard key={product} />
    </div>
  );
}
