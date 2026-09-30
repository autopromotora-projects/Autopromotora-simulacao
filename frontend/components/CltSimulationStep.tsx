"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { CltFeeTable, CltSimulation, Consult } from "@/lib/api/schemas";
import { brl, dateBR, pct } from "@/lib/format";
import { Button, ErrorAlert, Figure, inputClass, labelClass, Receipt } from "./ui";

/** Prazos aceitos pela tabela E pela faixa do cliente (limits da consulta de margem). */
export function installmentOptions(table: CltFeeTable | undefined, limits: Consult["limits"]): number[] {
  const min = limits?.installments_min ?? 1;
  const max = limits?.installments_max ?? Infinity;
  const options = table?.installment_options.length
    ? table.installment_options
    : Number.isFinite(max) ? Array.from({ length: max - min + 1 }, (_, i) => min + i) : [];
  return options.filter((n) => n >= min && n <= max);
}

type AmountMode = "disbursed_amount" | "installment_value";

export function CltSimulationStep({ consult, onRestart }: { consult: Consult; onRestart: () => void }) {
  const [tables, setTables] = useState<CltFeeTable[] | null>(null);
  const [tablesError, setTablesError] = useState<ApiError | null>(null);
  const [reloadTables, setReloadTables] = useState(0);
  const [tableId, setTableId] = useState("");
  const [installments, setInstallments] = useState<number | null>(null);
  const [mode, setMode] = useState<AmountMode>("disbursed_amount");
  const [amount, setAmount] = useState("");
  const [result, setResult] = useState<CltSimulation | null>(null);
  const [simError, setSimError] = useState<ApiError | null>(null);
  const [simulating, setSimulating] = useState(false);

  useEffect(() => {
    api.listCltFeeTables(consult.partner, consult.provider).then((t) => {
      setTables(t);
      setTableId((t.find((x) => x.is_default) ?? t[0])?.id ?? "");
    }, setTablesError);
  }, [consult.partner, consult.provider, reloadTables]);

  const table = tables?.find((t) => t.id === tableId);
  const options = installmentOptions(table, consult.limits);
  // Mantém o prazo escolhido se a nova tabela também o aceitar; senão, o maior disponível.
  const chosen = installments !== null && options.includes(installments) ? installments : (options.at(-1) ?? null);
  // "1.500,50" (pt-BR) ou "1500.50": com vírgula, os pontos são milhar.
  const value = Number(amount.includes(",") ? amount.replace(/\./g, "").replace(",", ".") : amount) || 0;
  const { limits } = consult;

  const change = <T,>(set: (v: T) => void) => (v: T) => { set(v); setResult(null); };

  async function simulate() {
    if (chosen === null) return;
    setSimulating(true);
    setSimError(null);
    try {
      setResult(await api.simulateClt({
        consult_id: consult.id,
        fee_table_id: tableId,
        installments: chosen,
        disbursed_amount: mode === "disbursed_amount" ? value : null,
        installment_value: mode === "installment_value" ? value : null,
      }));
    } catch (e) {
      setSimError(e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente."));
    } finally {
      setSimulating(false);
    }
  }

  return (
    <div className="space-y-6">
      <Figure label="Margem consignável disponível" value={brl(consult.available_margin)} cpf={consult.cpf_masked}>
        {limits && <>
          De {limits.installments_min} a {limits.installments_max} parcelas
          {limits.value_min !== null && limits.value_max !== null && <>, operação de {brl(limits.value_min)} a {brl(limits.value_max)}</>}
        </>}
      </Figure>

      <div>
        <label htmlFor="fee-table" className={labelClass}>Tabela de taxa</label>
        {tablesError ? (
          <ErrorAlert message={tablesError.message} onRetry={() => { setTablesError(null); setReloadTables((n) => n + 1); }} />
        ) : (
          <select id="fee-table" className={inputClass} value={tableId} disabled={!tables}
            onChange={(e) => change(setTableId)(e.target.value)}>
            {!tables && <option>Carregando…</option>}
            {tables?.map((t) => <option key={t.id} value={t.id}>{`${t.label}${t.monthly_rate !== null ? ` · ${pct(t.monthly_rate)} a.m.` : ""}`}</option>)}
          </select>
        )}
      </div>

      <div>
        <label htmlFor="installments" className={labelClass}>Prazo</label>
        {tables && !options.length ? (
          <ErrorAlert message="Esta tabela não tem prazos dentro da faixa do cliente. Escolha outra tabela." />
        ) : (
          <select id="installments" className={inputClass} value={chosen ?? ""} disabled={!tables}
            onChange={(e) => change(setInstallments)(Number(e.target.value))}>
            {options.map((n) => <option key={n} value={n}>{n} parcelas</option>)}
          </select>
        )}
      </div>

      <fieldset>
        <legend className={labelClass}>Simular por</legend>
        <div className="mt-1 flex flex-col gap-2 sm:flex-row sm:gap-6">
          {([["disbursed_amount", "Valor desejado"], ["installment_value", "Valor da parcela"]] as const).map(([m, label]) => (
            <label key={m} className="flex min-h-11 cursor-pointer items-center gap-2">
              <input type="radio" name="mode" className="size-5 accent-note" checked={mode === m}
                onChange={() => change(setMode)(m)} />
              {label}
            </label>
          ))}
        </div>
        <label htmlFor="amount" className="sr-only">{mode === "disbursed_amount" ? "Valor desejado" : "Valor da parcela"}</label>
        <input id="amount" inputMode="decimal" placeholder="R$ 0,00" className={inputClass} value={amount}
          aria-describedby="amount-hint"
          onChange={(e) => change(setAmount)(e.target.value.replace(/[^\d,.]/g, ""))} />
        <p id="amount-hint" className="mt-1 text-sm text-muted">
          {mode === "installment_value"
            ? `A parcela não pode passar da margem de ${brl(consult.available_margin)}.`
            : "Valor que o cliente quer receber."}
        </p>
      </fieldset>

      {simError && <ErrorAlert message={simError.message} onRetry={simulate} />}

      <div className="flex flex-col gap-3 sm:flex-row">
        <Button onClick={simulate} disabled={simulating || !tableId || chosen === null || value <= 0}>
          {simulating ? "Simulando…" : result ? "Simular novamente" : "Simular"}
        </Button>
        <Button variant="secondary" onClick={onRestart}>Nova consulta</Button>
      </div>

      <div aria-live="polite">
        {result && (
          <Receipt
            title="Valor liberado"
            amount={brl(result.disbursed_amount)}
            caption={<>{result.installments ?? chosen}× de <strong className="font-wide tabular-nums">{brl(result.installment_value)}</strong></>}
            rows={[
              ["Total a pagar", brl(result.operation_amount)],
              ["Valor de emissão", brl(result.issue_amount)],
              ["IOF", brl(result.iof)],
              ["Taxa mensal", pct(result.monthly_rate)],
              ["CET mensal", pct(result.cet)],
              ["1º vencimento", result.first_due_date ? dateBR(result.first_due_date) : "—"],
            ]}
          />
        )}
      </div>
    </div>
  );
}
