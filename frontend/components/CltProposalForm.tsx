"use client";

import { type FormEvent, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import { onlyDigits } from "@/lib/cpf";
import { maskPhone } from "@/lib/format";
import { Button, ErrorAlert, inputClass, labelClass } from "./ui";

const ADDRESS = [
  ["zip_code", "CEP", "numeric"], ["street", "Logradouro", "text"], ["number", "Número", "text"],
  ["district", "Bairro", "text"], ["city", "Cidade", "text"], ["state", "UF", "text"],
] as const;
const ACCOUNT = [
  ["bank", "Banco (código)"], ["branch", "Agência"], ["branch_digit", "Dígito da agência"],
  ["account", "Conta"], ["account_digit", "Dígito da conta"],
] as const;

/** Digitação da proposta no parceiro a partir da simulação aprovada. Validação fina fica no backend. */
export function CltProposalForm({ simulationId, bank, phone }: { simulationId: string; bank: string; phone: string }) {
  const [tel, setTel] = useState(maskPhone(phone));
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [number, setNumber] = useState("");

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setError("");
    setSending(true);
    try {
      const p = await api.createProposal({
        simulation_id: simulationId, phone: onlyDigits(tel),
        address: Object.fromEntries(ADDRESS.map(([k]) => [k, f[k].trim()])),
        bank_account: { account_type: f.account_type, ...Object.fromEntries(ACCOUNT.map(([k]) => [k, f[k].trim()])) },
      });
      setNumber(p.number);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Ocorreu um erro inesperado.");
    }
    setSending(false);
  }

  if (number) {
    return <p role="status" className="border-l-4 border-note bg-note-soft px-4 py-3">Proposta digitada no {bank}: <strong className="tabular-nums">{number}</strong></p>;
  }

  const id = (k: string) => `${simulationId}-${k}`;
  return (
    <form onSubmit={submit} className="space-y-4 rounded-md border border-line p-4">
      <h3 className="font-semibold">Digitar proposta · {bank}</h3>
      <div>
        <label htmlFor={id("phone")} className={labelClass}>Celular</label>
        <input id={id("phone")} required inputMode="tel" className={inputClass} value={tel} onChange={(e) => setTel(maskPhone(e.target.value))} />
      </div>
      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className={`${labelClass} mb-2`}>Endereço</legend>
        {ADDRESS.map(([k, label, mode]) => (
          <div key={k}>
            <label htmlFor={id(k)} className={labelClass}>{label}</label>
            <input id={id(k)} name={k} required inputMode={mode} maxLength={k === "state" ? 2 : undefined} className={inputClass} />
          </div>
        ))}
      </fieldset>
      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className={`${labelClass} mb-2`}>Conta para crédito</legend>
        <div>
          <label htmlFor={id("account_type")} className={labelClass}>Tipo de conta</label>
          <select id={id("account_type")} name="account_type" className={inputClass} defaultValue="checking">
            <option value="checking">Conta corrente</option>
            <option value="savings">Poupança</option>
            <option value="salary">Conta salário</option>
          </select>
        </div>
        {ACCOUNT.map(([k, label]) => (
          <div key={k}>
            <label htmlFor={id(k)} className={labelClass}>{label}</label>
            <input id={id(k)} name={k} required={k !== "branch_digit"} inputMode="numeric" className={inputClass} />
          </div>
        ))}
      </fieldset>
      {error && <ErrorAlert message={error} />}
      <Button type="submit" disabled={sending}>{sending ? "Enviando…" : "Digitar proposta"}</Button>
    </form>
  );
}
