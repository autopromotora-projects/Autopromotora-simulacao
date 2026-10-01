"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { Consult } from "@/lib/api/schemas";
import { pollUntil, PollTimeoutError } from "@/lib/polling";
import { CltConsentStep } from "./CltConsentStep";
import { CltSimulationStep } from "./CltSimulationStep";
import { Button, ErrorAlert, Notice, Steps } from "./ui";

type State =
  | { step: 1 }
  | { step: 2; consultId: string }
  | { step: 3; consult: Consult };

const TITLES = { 1: "Autorização do cliente", 2: "Consultando margem", 3: "Simulação" } as const;

export function CltWizard({ partner }: { partner: string }) {
  const [state, setState] = useState<State>({ step: 1 });
  const heading = useRef<HTMLHeadingElement>(null);

  // Leva o foco ao título a cada troca de passo (leitores de tela anunciam o novo passo).
  useEffect(() => heading.current?.focus(), [state.step]);

  const onSuccess = useCallback((consult: Consult) => setState((s) => (s.step === 2 ? { step: 3, consult } : s)), []);
  const restart = useCallback(() => setState({ step: 1 }), []);

  return (
    <div className="space-y-6">
      <Steps titles={TITLES} current={state.step} />

      <h2 ref={heading} tabIndex={-1} className="font-wide text-xl font-semibold outline-none">{TITLES[state.step]}</h2>

      {state.step === 1 && <CltConsentStep partner={partner} onSubmit={(consultId) => setState({ step: 2, consultId })} />}
      {state.step === 2 && (
        <ConsultWaiting consultId={state.consultId} onSuccess={onSuccess} onBack={restart} />
      )}
      {state.step === 3 && <CltSimulationStep consult={state.consult} onRestart={restart} />}
    </div>
  );
}

type Phase =
  | { kind: "waiting" }
  | { kind: "fail"; consult: Consult }
  | { kind: "timeout" }
  | { kind: "error"; error: ApiError };

function ConsultWaiting({ consultId, onSuccess, onBack }: {
  consultId: string;
  onSuccess: (consult: Consult) => void;
  onBack: () => void;
}) {
  const [phase, setPhase] = useState<Phase>({ kind: "waiting" });
  const [round, setRound] = useState(1);
  const [actionUrl, setActionUrl] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    // A consulta na Dataprev pode levar alguns minutos: espera até 5 min.
    pollUntil(() => api.getConsult(consultId), (c) => { setActionUrl(c.action_url ?? null); return c.status !== "pending"; },
      { signal: controller.signal, initialDelayMs: 1000, timeoutMs: 300000 })
      .then((c) => (c.status === "success" ? onSuccess(c) : setPhase({ kind: "fail", consult: c })))
      .catch((e) => {
        if (controller.signal.aborted) return;
        setPhase(e instanceof PollTimeoutError ? { kind: "timeout" }
          : { kind: "error", error: e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado.") });
      });
    return () => controller.abort();
  }, [consultId, round, onSuccess]);

  const pollAgain = () => { setPhase({ kind: "waiting" }); setRound((n) => n + 1); };

  return (
    <div className="space-y-4">
      <div aria-live="polite" role="status">
        {phase.kind === "waiting" && (
          <Notice tone="wait">
            Autorização enviada. O banco está consultando a margem consignável do cliente na Dataprev; isso pode levar alguns minutos.
          </Notice>
        )}
        {phase.kind === "timeout" && (
          <Notice tone="warn">
            A consulta está demorando mais que o normal. Você pode continuar aguardando ou voltar mais tarde.
          </Notice>
        )}
        {actionUrl && phase.kind !== "fail" && (
          <Notice tone="warn">
            O cliente precisa aceitar o termo de autorização em{" "}
            <a href={actionUrl} target="_blank" rel="noreferrer" className="font-medium underline">{actionUrl}</a>.
            A consulta continua assim que o termo for aceito.
          </Notice>
        )}
      </div>

      {phase.kind === "fail" && <ErrorAlert message={phase.consult.error?.message ?? "Não foi possível consultar a margem."} />}
      {phase.kind === "error" && <ErrorAlert message={phase.error.message} onRetry={pollAgain} />}

      <div className="flex flex-col gap-3 sm:flex-row">
        {phase.kind === "timeout" && <Button onClick={pollAgain}>Continuar aguardando</Button>}
        <Button variant="secondary" onClick={onBack}>{phase.kind === "fail" ? "Nova consulta" : "Voltar"}</Button>
      </div>
    </div>
  );
}
