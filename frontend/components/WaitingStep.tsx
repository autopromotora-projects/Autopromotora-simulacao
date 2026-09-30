"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { BalanceMode, BalanceQuery } from "@/lib/api/schemas";
import { guidanceFor } from "@/lib/guidance";
import { pollUntil, PollTimeoutError } from "@/lib/polling";
import { Button, ErrorAlert, Notice } from "./ui";

const WAITING_TEXT: Record<BalanceMode, string> = {
  webhook: "O banco está consultando o saldo FGTS do cliente. Isso pode levar de alguns segundos a poucos minutos.",
  polling: "Estamos acompanhando a consulta junto ao banco. Isso pode levar de alguns segundos a poucos minutos.",
  sync: "Consultando o saldo FGTS do cliente…",
};

type Phase =
  | { kind: "waiting" }
  | { kind: "fail"; query: BalanceQuery }
  | { kind: "timeout" }
  | { kind: "error"; error: ApiError };

interface Props {
  queryId: string;
  initial: BalanceQuery | null; // já resolvida (ex.: modo sync com falha): não faz polling
  mode: BalanceMode;
  providerName: string | null;
  onSuccess: (query: BalanceQuery) => void;
  onBack: () => void;
}

export function WaitingStep({ queryId, initial, mode, providerName, onSuccess, onBack }: Props) {
  const [phase, setPhase] = useState<Phase>(initial?.status === "fail" ? { kind: "fail", query: initial } : { kind: "waiting" });
  const [round, setRound] = useState(initial?.status === "fail" ? 0 : 1); // cada rodada > 0 dispara um polling
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (!round) return;
    const controller = new AbortController();
    pollUntil(() => api.getBalanceQuery(queryId), (q) => q.status !== "pending", { signal: controller.signal })
      .then((q) => (q.status === "success" ? onSuccess(q) : setPhase({ kind: "fail", query: q })))
      .catch((e) => {
        if (controller.signal.aborted) return;
        setPhase(e instanceof PollTimeoutError ? { kind: "timeout" }
          : { kind: "error", error: e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado.") });
      });
    return () => controller.abort();
  }, [queryId, round, onSuccess]);

  function pollAgain() {
    setPhase({ kind: "waiting" });
    setRound((n) => n + 1);
  }

  async function refresh() {
    setRefreshing(true);
    try {
      await api.refreshBalanceQuery(queryId);
      pollAgain();
    } catch (e) {
      setPhase({ kind: "error", error: e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado.") });
    } finally {
      setRefreshing(false);
    }
  }

  const guidance = phase.kind === "fail" ? guidanceFor(phase.query.error?.code, providerName) : null;

  return (
    <div className="space-y-4">
      <div aria-live="polite" role="status" className="space-y-3">
        {phase.kind === "waiting" && (
          <Notice tone="wait">{WAITING_TEXT[mode]}</Notice>
        )}
        {phase.kind === "timeout" && (
          <Notice tone="warn">
            A consulta está demorando mais que o normal. Você pode continuar aguardando ou voltar mais tarde.
          </Notice>
        )}
      </div>

      {phase.kind === "fail" && (
        <ErrorAlert message={phase.query.error?.message ?? "Não foi possível consultar o saldo."}>
          {guidance && (
            <div className="mt-3">
              <p className="font-medium">{guidance.title}</p>
              <ol className="mt-2 list-decimal space-y-1 pl-5">
                {guidance.steps.map((s) => <li key={s}>{s}</li>)}
              </ol>
            </div>
          )}
        </ErrorAlert>
      )}
      {phase.kind === "error" && <ErrorAlert message={phase.error.message} onRetry={pollAgain} />}

      <div className="flex flex-col gap-3 sm:flex-row">
        {phase.kind === "fail" && (
          <Button onClick={refresh} disabled={refreshing}>{refreshing ? "Consultando…" : "Consultar novamente"}</Button>
        )}
        {phase.kind === "timeout" && <Button onClick={pollAgain}>Continuar aguardando</Button>}
        <Button variant="secondary" onClick={onBack}>Voltar</Button>
      </div>
    </div>
  );
}
