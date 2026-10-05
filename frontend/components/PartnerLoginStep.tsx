"use client";

import { useState } from "react";
import { api, ApiError, AUTH_ERROR } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { Button, ErrorAlert, inputClass, labelClass } from "./ui";

/** Login do usuário no parceiro. A senha vai só para o backend, que guarda o token e devolve uma sessão.
 * Os campos extras (ex.: Client ID da V8) só aparecem no primeiro acesso: o backend grava após o login aceito.
 * Depois de um erro de login eles aparecem opcionais, para corrigir um valor salvo errado. */
export function PartnerLoginStep({ partner, onLogin }: { partner: Partner; onLogin: () => void }) {
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const extraRequired = error?.code === "LOGIN_FIELDS_REQUIRED";
  const showExtra = extraRequired || error?.code === AUTH_ERROR;

  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api.partnerLogin(partner.slug, Object.fromEntries([...data].map(([k, v]) => [k, String(v)]).filter(([, v]) => v)));
      onLogin();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-5">
      <p className="text-muted">Entre com seu usuário da {partner.name} para continuar.</p>
      <div>
        <label htmlFor="partner-login" className={labelClass}>{partner.login_labels.login}</label>
        <input id="partner-login" name="login" required autoComplete="username" className={inputClass} />
      </div>
      <div>
        <label htmlFor="partner-senha" className={labelClass}>{partner.login_labels.senha}</label>
        <input id="partner-senha" name="senha" type="password" required autoComplete="current-password" className={inputClass} />
      </div>
      {showExtra && partner.login_fields.map((f) => (
        <div key={f.name}>
          <label htmlFor={`partner-${f.name}`} className={labelClass}>{f.label}</label>
          <input id={`partner-${f.name}`} name={f.name} required={extraRequired} autoComplete="off" className={inputClass} />
        </div>
      ))}
      {error && <ErrorAlert message={error.message} />}
      <Button type="submit" disabled={busy} className="w-full sm:w-auto">{busy ? "Entrando…" : "Entrar"}</Button>
    </form>
  );
}
