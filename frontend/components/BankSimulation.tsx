"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { AllPartners, type Target, targetsFor } from "./AllPartners";
import { Button, ErrorAlert, labelClass } from "./ui";

/** Escolha de um banco (parceiro · instituição) e o fluxo de consulta/simulação só nele. */
export function BankSimulation() {
  const [targets, setTargets] = useState<Target[] | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reload, setReload] = useState(0);
  const [chosen, setChosen] = useState<Target | null>(null);

  useEffect(() => { api.listPartners("clt").then((ps) => setTargets(targetsFor(ps)), setLoadError); }, [reload]);

  if (loadError) return <ErrorAlert message={loadError.message} onRetry={() => { setLoadError(null); setReload((n) => n + 1); }} />;
  if (!targets) return <p role="status" className="text-muted">Carregando bancos…</p>;
  if (!targets.length) return <ErrorAlert message="Nenhum banco de Crédito CLT disponível no momento." />;

  if (chosen) {
    // Só a instituição escolhida: a consulta e a simulação rodam num alvo apenas.
    const partner: Partner = { ...chosen.partner, providers: chosen.partner.providers.filter((p) => p.slug === chosen.provider) };
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p><span className="text-sm text-muted">Banco</span> <strong className="font-wide">{chosen.label}</strong></p>
          <Button variant="secondary" onClick={() => setChosen(null)}>Trocar banco</Button>
        </div>
        <AllPartners key={chosen.key} partner={partner} />
      </div>
    );
  }

  return (
    <fieldset>
      <legend className={`${labelClass} mb-2`}>Escolha o banco</legend>
      <ul className="grid gap-3 sm:grid-cols-2">
        {targets.map((t) => {
          const c = t.partner.capabilities;
          return (
            <li key={t.key}>
              <button type="button" onClick={() => setChosen(t)}
                className="flex min-h-11 w-full flex-col items-start rounded-md border border-line bg-paper px-4 py-3 text-left hover:border-note hover:bg-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-note">
                <span className="font-wide font-semibold">{t.label}</span>
                <span className="text-sm text-muted tabular-nums">
                  {c.min_installments} a {c.max_installments} parcelas{c.proposal ? " · digitação da proposta" : ""}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}
