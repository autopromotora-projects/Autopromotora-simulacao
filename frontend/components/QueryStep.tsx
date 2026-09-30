"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { api, ApiError, AUTH_ERROR, isLoggedIn } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { isValidCpf, maskCpf, onlyDigits } from "@/lib/cpf";
import { PartnerLoginStep } from "./PartnerLoginStep";
import { Button, ErrorAlert, fieldErrorClass, inputClass, labelClass } from "./ui";

export interface QuerySubmit {
  partner: Partner;
  provider: string | null;
  cpf: string;
}

export function QueryStep({ partner, onSubmit }: { partner: string; onSubmit: (data: QuerySubmit) => Promise<void> }) {
  const [partners, setPartners] = useState<Partner[] | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [reload, setReload] = useState(0);
  const [, setLoggedIn] = useState(0);  // re-renderiza após o login

  useEffect(() => {
    api.listPartners().then((all) => setPartners(all.filter((p) => p.slug === partner)), setLoadError);
  }, [reload, partner]);

  const schema = useMemo(() => z.object({
    partner: z.string().min(1, "Selecione o parceiro."),
    provider: z.string(),
    cpf: z.string().refine(isValidCpf, "CPF inválido. Confira os números digitados."),
  }).superRefine((v, ctx) => {
    const partner = partners?.find((p) => p.slug === v.partner);
    if (partner?.providers.length && !v.provider) {
      ctx.addIssue({ code: "custom", path: ["provider"], message: "Selecione a instituição financeira." });
    }
  }), [partners]);

  const { register, handleSubmit, control, setValue, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { partner: "", provider: "", cpf: "" },
  });

  // Um único parceiro: já vem selecionado.
  useEffect(() => {
    if (partners?.length === 1) setValue("partner", partners[0].slug);
  }, [partners, setValue]);

  const partnerSlug = useWatch({ control, name: "partner" });
  const selected = partners?.find((p) => p.slug === partnerSlug);

  if (loadError) return <ErrorAlert message={loadError.message} onRetry={() => { setLoadError(null); setReload((n) => n + 1); }} />;
  if (!partners) return <p role="status" className="text-muted">Carregando parceiros…</p>;
  if (!partners.length) return <ErrorAlert message="Este parceiro não está disponível para FGTS no momento." />;
  // Parceiro com login do usuário (ex.: V8): pede as credenciais ao entrar na página.
  const loginPartner = partners.find((p) => p.requires_login);
  if (loginPartner && !isLoggedIn(loginPartner.slug)) {
    return <PartnerLoginStep partner={loginPartner} onLogin={() => { setSubmitError(null); setLoggedIn((n) => n + 1); }} />;
  }

  const submit = handleSubmit(async (v) => {
    setSubmitError(null);
    try {
      await onSubmit({ partner: selected!, provider: v.provider || null, cpf: onlyDigits(v.cpf) });
    } catch (e) {
      setSubmitError(e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente."));
      if (e instanceof ApiError && e.code === AUTH_ERROR) setLoggedIn((n) => n + 1);  // sessão expirou: volta ao login
    }
  });

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      {partners.length > 1 && <div>
        <label htmlFor="partner" className={labelClass}>Parceiro</label>
        <select
          id="partner"
          className={inputClass}
          aria-invalid={!!errors.partner}
          aria-describedby={errors.partner ? "partner-error" : undefined}
          {...register("partner", { onChange: () => setValue("provider", "") })}
        >
          <option value="">Selecione…</option>
          {partners.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
        </select>
        {errors.partner && <p id="partner-error" className={fieldErrorClass}>{errors.partner.message}</p>}
      </div>}

      {!!selected?.providers.length && (
        <div>
          <label htmlFor="provider" className={labelClass}>Instituição financeira</label>
          <select
            id="provider"
            className={inputClass}
            aria-invalid={!!errors.provider}
            aria-describedby={errors.provider ? "provider-error" : undefined}
            {...register("provider")}
          >
            <option value="">Selecione…</option>
            {selected.providers.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </select>
          {errors.provider && <p id="provider-error" className={fieldErrorClass}>{errors.provider.message}</p>}
        </div>
      )}

      <div>
        <label htmlFor="cpf" className={labelClass}>CPF do cliente</label>
        <input
          id="cpf"
          inputMode="numeric"
          autoComplete="off"
          placeholder="000.000.000-00"
          className={inputClass}
          aria-invalid={!!errors.cpf}
          aria-describedby={errors.cpf ? "cpf-error" : undefined}
          {...register("cpf", { onChange: (e) => setValue("cpf", maskCpf(e.target.value)) })}
        />
        {errors.cpf && <p id="cpf-error" className={fieldErrorClass}>{errors.cpf.message}</p>}
      </div>

      {submitError && <ErrorAlert message={submitError.message} />}

      <Button type="submit" disabled={isSubmitting} className="w-full sm:w-auto">
        {isSubmitting ? "Consultando…" : "Consultar saldo"}
      </Button>
    </form>
  );
}
