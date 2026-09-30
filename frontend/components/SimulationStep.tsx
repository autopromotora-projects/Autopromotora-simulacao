"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { BalanceQuery, FeeTable, Partner, Simulation } from "@/lib/api/schemas";
import { brl, dateBR, pct } from "@/lib/format";
import { initialSelection, toggleInstallment } from "@/lib/installments";
import { Button, ErrorAlert, Figure, inputClass, labelClass, Receipt } from "./ui";

interface Props {
  query: BalanceQuery;
  partner: Partner;
  onRestart: () => void;
}

export function SimulationStep({ query, partner, onRestart }: Props) {
  const { requires_fee_table, min_installments: min, max_installments: max } = partner.capabilities;
  const limits = { min, max };
  const [selected, setSelected] = useState(() => initialSelection(query.installments.length, limits));
  const [tables, setTables] = useState<FeeTable[] | null>(requires_fee_table ? null : []);
  const [tableId, setTableId] = useState("");
  const [target, setTarget] = useState("");
  const [tablesError, setTablesError] = useState<ApiError | null>(null);
  const [reloadTables, setReloadTables] = useState(0);
  const [result, setResult] = useState<Simulation | null>(null);
  const [simError, setSimError] = useState<ApiError | null>(null);
  const [simulating, setSimulating] = useState(false);

  useEffect(() => {
    if (!requires_fee_table) return;
    api.listFeeTables(query.partner, query.provider).then((t) => {
      setTables(t);
      setTableId((t.find((x) => x.is_default) ?? t[0])?.id ?? "");
    }, setTablesError);
  }, [requires_fee_table, query.partner, query.provider, reloadTables]);

  const notEnough = query.installments.length < min;
  const atMin = selected.length <= min;

  async function simulate() {
    setSimulating(true);
    setSimError(null);
    try {
      setResult(await api.simulate({
        balance_query_id: query.id,
        fee_table_id: tableId || null,
        target_amount: Number(target.replace(",", ".")) || 0,
        installments: selected.map((i) => query.installments[i]),
      }));
    } catch (e) {
      setSimError(e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente."));
    } finally {
      setSimulating(false);
    }
  }

  return (
    <div className="space-y-6">
      <Figure label="Saldo FGTS disponível" value={brl(query.amount)} cpf={query.cpf_masked} />

      <fieldset>
        <legend className={labelClass}>Parcelas a antecipar</legend>
        <p id="installments-hint" className="text-sm text-muted">
          Selecione de {min} a {max} parcelas. {selected.length} selecionada(s).
        </p>
        {notEnough ? (
          <ErrorAlert message={`São necessárias pelo menos ${min} parcelas disponíveis para simular.`} />
        ) : (
          <ul className="mt-2 divide-y divide-line rounded-md border border-line">
            {query.installments.map((inst, i) => {
              const checked = selected.includes(i);
              const locked = checked ? atMin : selected.length >= max;
              return (
                <li key={inst.due_date}>
                  <label className={`flex min-h-11 items-center gap-3 px-3 py-2 ${locked ? "opacity-60" : "cursor-pointer"}`}>
                    <input
                      type="checkbox"
                      className="size-5 accent-note"
                      checked={checked}
                      disabled={locked}
                      aria-describedby="installments-hint"
                      onChange={() => { setSelected((s) => toggleInstallment(s, i, limits)); setResult(null); }}
                    />
                    <span className="flex-1">{dateBR(inst.due_date)}</span>
                    <span className="font-medium tabular-nums">{brl(inst.amount)}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
        {atMin && !notEnough && (
          <p className="mt-2 text-sm text-muted" aria-live="polite">
            Mínimo de {min} parcelas: não é possível desmarcar mais.
          </p>
        )}
      </fieldset>

      {requires_fee_table && (
        <div>
          <label htmlFor="fee-table" className={labelClass}>Tabela de taxa</label>
          {tablesError ? (
            <ErrorAlert message={tablesError.message} onRetry={() => { setTablesError(null); setReloadTables((n) => n + 1); }} />
          ) : (
            <select id="fee-table" className={inputClass} value={tableId} disabled={!tables}
              onChange={(e) => { setTableId(e.target.value); setResult(null); }}>
              {!tables && <option>Carregando…</option>}
              {tables?.map((t) => (
                <option key={t.id} value={t.id}>{`${t.label}${t.monthly_rate !== null ? ` · ${pct(t.monthly_rate)} a.m.` : ""}`}</option>
              ))}
            </select>
          )}
        </div>
      )}

      <div>
        <label htmlFor="target" className={labelClass}>Valor desejado (opcional)</label>
        <input id="target" inputMode="decimal" placeholder="Deixe em branco para o máximo" className={inputClass}
          value={target} onChange={(e) => { setTarget(e.target.value.replace(/[^\d,.]/g, "")); setResult(null); }} />
      </div>

      {simError && <ErrorAlert message={simError.message} onRetry={simulate} />}

      <div className="flex flex-col gap-3 sm:flex-row">
        <Button onClick={simulate} disabled={simulating || notEnough || (requires_fee_table && !tableId)}>
          {simulating ? "Simulando…" : result ? "Simular novamente" : "Simular"}
        </Button>
        <Button variant="secondary" onClick={onRestart}>Nova consulta</Button>
      </div>

      <div aria-live="polite">
        {result && (
          <Receipt
            title="Valor líquido a receber"
            amount={brl(result.available_balance)}
            rows={[
              ["Valor total bloqueado", brl(result.total_balance)],
              ["Valor de emissão", brl(result.emission_amount)],
              ["IOF", brl(result.iof)],
              ["Tarifa de cadastro", brl(result.tc)],
              ["Taxa mensal", pct(result.monthly_rate)],
              ["CET mensal", pct(result.cet)],
              ["CET anual", pct(result.annual_cet)],
              ["Parcelas", String(result.total_installments ?? "—")],
            ]}
          />
        )}
      </div>
    </div>
  );
}
