"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import type { Me } from "@/lib/api/schemas";
import { isValidCpf, maskCpf, onlyDigits } from "@/lib/cpf";
import { Button, ErrorAlert, fieldErrorClass, inputClass, labelClass } from "./ui";

type Bank = Me["partners"][number];

const asApiError = (e: unknown) => e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente.");

/** Entrada do operador (CPF + senha). CPF novo: o backend responde OPERATOR_NOT_FOUND e pedimos a confirmação. */
function OperatorLogin({ onLogin }: { onLogin: () => void }) {
  const [cpf, setCpf] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const password = String(data.get("password"));
    if (!isValidCpf(cpf)) return setError("CPF inválido. Confira os números digitados.");
    if (creating && password !== data.get("confirm")) return setError("As senhas não conferem.");
    setBusy(true);
    setError("");
    try {
      await api.login({ cpf: onlyDigits(cpf), password, create: creating });
      onLogin();
    } catch (err) {
      const apiErr = asApiError(err);
      if (apiErr.code === "OPERATOR_NOT_FOUND") setCreating(true);
      setError(apiErr.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      <p className="text-muted">
        {creating ? "Primeiro acesso: crie a senha do sistema (mínimo 8 caracteres)." : "Entre com seu CPF e a senha do sistema."}
      </p>
      <div>
        <label htmlFor="op-cpf" className={labelClass}>Seu CPF</label>
        <input id="op-cpf" inputMode="numeric" autoComplete="username" placeholder="000.000.000-00" className={inputClass}
          value={cpf} onChange={(e) => { setCpf(maskCpf(e.target.value)); setCreating(false); }} />
      </div>
      <div>
        <label htmlFor="op-password" className={labelClass}>Senha</label>
        <input id="op-password" name="password" type="password" required className={inputClass}
          autoComplete={creating ? "new-password" : "current-password"} />
      </div>
      {creating && (
        <div>
          <label htmlFor="op-confirm" className={labelClass}>Confirme a senha</label>
          <input id="op-confirm" name="confirm" type="password" required autoComplete="new-password" className={inputClass} />
        </div>
      )}
      {error && <p role="alert" className={fieldErrorClass}>{error}</p>}
      <Button type="submit" disabled={busy} className="w-full sm:w-auto">
        {busy ? "Entrando…" : creating ? "Criar e entrar" : "Entrar"}
      </Button>
    </form>
  );
}

/** Login em um banco. O backend testa no banco e só salva (criptografado) se o banco aceitar. */
function BankForm({ bank, onSaved }: { bank: Bank; onSaved: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)]));
    setBusy(true);
    setError("");
    try {
      await api.connectPartner(bank.slug, data);
      onSaved();
    } catch (err) {
      setError(asApiError(err).message);
    } finally {
      setBusy(false);
    }
  }

  const fields = [
    { name: "login", label: bank.login_labels.login, type: "text" },
    { name: "senha", label: bank.login_labels.senha, type: "password" },
    ...bank.login_fields.map((f) => ({ ...f, type: "text" })),
  ];
  return (
    <form onSubmit={submit} className="mt-3 w-full space-y-4">
      {fields.map((f) => (
        <div key={f.name}>
          <label htmlFor={`${bank.slug}-${f.name}`} className={labelClass}>{f.label}</label>
          <input id={`${bank.slug}-${f.name}`} name={f.name} type={f.type} required autoComplete="off" className={inputClass} />
        </div>
      ))}
      {error && <p role="alert" className={fieldErrorClass}>{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? "Testando login…" : `Salvar login no ${bank.name}`}</Button>
    </form>
  );
}

/** Um login por banco; o operador pode pular qualquer um (banco sem login fica fora das consultas). */
function BanksStep({ me, onChange, onDone }: { me: Me; onChange: () => void; onDone: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  // Login salvo pode parar de funcionar (senha trocada, IP bloqueado): testa ao abrir a tela, antes da consulta.
  // Chave: slug; valor: null testando, "" ok, texto = erro do banco.
  const [check, setCheck] = useState<Record<string, string | null>>(
    () => Object.fromEntries(me.partners.filter((b) => b.connected).map((b) => [b.slug, null])));
  useEffect(() => {
    for (const b of me.partners.filter((x) => x.connected)) {
      api.testPartner(b.slug).then(() => "", (e) => asApiError(e).message)
        .then((r) => setCheck((c) => ({ ...c, [b.slug]: r })));
    }
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps -- só ao abrir; salvar um login já testa no banco
  return (
    <div className="space-y-6">
      <p className="text-muted">
        Entre nos bancos em que você opera. Os logins ficam salvos para o seu CPF; banco sem login fica de fora das consultas.
      </p>
      <ul className="divide-y divide-line rounded-md border border-line">
        {me.partners.map((b) => {
          const c = check[b.slug];
          const [text, tone] = !b.connected ? ["Sem login", "text-muted"] : c === null ? ["Testando login…", "text-muted"]
            : c ? ["Login com erro", "text-alert"] : ["Conectado", "text-note"];
          return (
          <li key={b.slug} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
            <span className="font-medium">{b.name}</span>
            <span className="flex items-center gap-3">
              <span role="status" className={`text-sm ${tone}`}>{text}</span>
              <Button variant="secondary" aria-expanded={open === b.slug} onClick={() => setOpen(open === b.slug ? null : b.slug)}>
                {open === b.slug ? "Fechar" : b.connected ? "Trocar login" : "Entrar"}
              </Button>
            </span>
            {b.connected && c && <p role="alert" className="w-full text-sm text-alert">{c}</p>}
            {open === b.slug && <BankForm bank={b} onSaved={() => { setOpen(null); setCheck((x) => ({ ...x, [b.slug]: "" })); onChange(); }} />}
          </li>
          );
        })}
      </ul>
      <Button onClick={onDone} className="w-full sm:w-auto">
        {me.partners.every((b) => b.connected) ? "Continuar" : "Continuar sem os bancos sem login"}
      </Button>
    </div>
  );
}

/** Exige o login do operador; depois mostra os bancos (pulado quando todos já têm login) e então o sistema. */
export function OperatorGate({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);  // undefined: carregando; null: fora do sistema
  const [step, setStep] = useState<"banks" | "app" | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const load = useCallback(() => api.me().then((m) => {
    setMe(m);
    setStep((s) => s ?? (m.partners.every((b) => b.connected) ? "app" : "banks"));
  }, (e) => {
    const err = asApiError(e);
    if (err.status === 401) setMe(null);
    else setLoadError(err);
  }), []);
  useEffect(() => { void load(); }, [load]);

  async function logout() {
    await api.logout().catch(() => undefined);
    setStep(null);
    setMe(null);
  }

  if (loadError) return <ErrorAlert message={loadError.message} onRetry={() => { setLoadError(null); void load(); }} />;
  if (me === undefined) return <p role="status" className="text-muted">Carregando…</p>;
  if (me === null) return <OperatorLogin onLogin={load} />;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3 text-sm">
        <span className="text-muted">Operador <span className="tabular-nums text-ink">{me.cpf_masked}</span></span>
        <span className="flex gap-2">
          {step === "app" && <Button variant="secondary" onClick={() => setStep("banks")}>Bancos</Button>}
          <Button variant="secondary" onClick={logout}>Sair</Button>
        </span>
      </div>
      {step === "banks" ? <BanksStep me={me} onChange={load} onDone={() => setStep("app")} /> : children}
    </div>
  );
}
