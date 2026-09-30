"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { Button, ErrorAlert, inputClass, labelClass } from "./ui";

/** Login do usuário no parceiro. A senha vai só para o backend, que guarda o token e devolve uma sessão. */
export function PartnerLoginStep({ partner, onLogin }: { partner: Partner; onLogin: () => void }) {
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api.partnerLogin(partner.slug, Object.fromEntries([...data].map(([k, v]) => [k, String(v)])));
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
        <label htmlFor="partner-login" className={labelClass}>Login</label>
        <input id="partner-login" name="login" required autoComplete="username" className={inputClass} />
      </div>
      <div>
        <label htmlFor="partner-senha" className={labelClass}>Senha</label>
        <input id="partner-senha" name="senha" type="password" required autoComplete="current-password" className={inputClass} />
      </div>
      {partner.login_fields.map((f) => (
        <div key={f.name}>
          <label htmlFor={`partner-${f.name}`} className={labelClass}>{f.label}</label>
          <input id={`partner-${f.name}`} name={f.name} required autoComplete="off" className={inputClass} />
        </div>
      ))}
      {error && <ErrorAlert message={error.message} />}
      <Button type="submit" disabled={busy} className="w-full sm:w-auto">{busy ? "Entrando…" : "Entrar"}</Button>
    </form>
  );
}
