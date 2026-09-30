"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api/client";
import type { BalanceQuery, Partner } from "@/lib/api/schemas";
import { QueryStep, type QuerySubmit } from "./QueryStep";
import { Steps } from "./ui";
import { SimulationStep } from "./SimulationStep";
import { WaitingStep } from "./WaitingStep";

type State =
  | { step: 1 }
  | { step: 2; partner: Partner; provider: string | null; queryId: string; initial: BalanceQuery | null }
  | { step: 3; partner: Partner; query: BalanceQuery };

const TITLES = { 1: "Consulta de saldo", 2: "Aguardando saldo", 3: "Simulação" } as const;

export function FgtsWizard({ partner: partnerSlug }: { partner: string }) {
  const [state, setState] = useState<State>({ step: 1 });
  const heading = useRef<HTMLHeadingElement>(null);

  // Leva o foco ao título a cada troca de passo (leitores de tela anunciam o novo passo).
  useEffect(() => heading.current?.focus(), [state.step]);

  async function start({ partner, provider, cpf }: QuerySubmit) {
    const created = await api.createBalanceQuery({ partner: partner.slug, provider, cpf });
    // Resultado imediato (ex.: balance_mode "sync"): pula o passo de espera.
    const initial = created.status === "pending" ? null : await api.getBalanceQuery(created.id);
    if (initial?.status === "success") setState({ step: 3, partner, query: initial });
    else setState({ step: 2, partner, provider, queryId: created.id, initial });
  }

  const partner = state.step > 1 ? (state as Extract<State, { partner: Partner }>).partner : null;
  const onSuccess = useCallback((query: BalanceQuery) => {
    setState((s) => (s.step === 2 ? { step: 3, partner: s.partner, query } : s));
  }, []);
  const restart = useCallback(() => setState({ step: 1 }), []);

  return (
    <div className="space-y-6">
      <Steps titles={TITLES} current={state.step} />

      <h2 ref={heading} tabIndex={-1} className="font-wide text-xl font-semibold outline-none">{TITLES[state.step]}</h2>

      {state.step === 1 && <QueryStep partner={partnerSlug} onSubmit={start} />}
      {state.step === 2 && (
        <WaitingStep
          queryId={state.queryId}
          initial={state.initial}
          mode={state.partner.capabilities.balance_mode}
          providerName={state.partner.providers.find((p) => p.slug === state.provider)?.name ?? null}
          onSuccess={onSuccess}
          onBack={restart}
        />
      )}
      {state.step === 3 && partner && <SimulationStep query={state.query} partner={partner} onRestart={restart} />}
    </div>
  );
}
