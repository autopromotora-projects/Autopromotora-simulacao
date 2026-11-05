"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { api, ApiError } from "@/lib/api/client";
import type { Partner } from "@/lib/api/schemas";
import { isValidCpf, maskCpf, onlyDigits } from "@/lib/cpf";
import { deviceInfo } from "@/lib/device";
import { maskPhone } from "@/lib/format";
import { Button, ErrorAlert, fieldErrorClass, inputClass, labelClass } from "./ui";

const schema = z.object({
  cpf: z.string().refine(isValidCpf, "CPF inválido. Confira os números digitados."),
  name: z.string().trim().min(3, "Informe o nome completo."),
  gender: z.enum(["male", "female"], { message: "Selecione o sexo." }),
  birth_date: z.string().min(1, "Informe a data de nascimento."),
  email: z.email("E-mail inválido."),
  phone: z.string().refine((v) => [10, 11].includes(onlyDigits(v).length), "Informe o celular com DDD."),
  consent: z.literal(true, { message: "O cliente precisa aceitar o termo para continuar." }),
});

/** Dados do cliente sem parceiro/instituição: a consulta em todos os parceiros completa cada um. */
export type ConsultBase = Omit<Parameters<typeof api.createConsult>[0], "partner" | "provider">;

type Submit = (data: ConsultBase, partners: Partner[]) => Promise<void>;
type Field = "name" | "gender" | "birth_date" | "email" | "phone";
const ALL_FIELDS: Field[] = ["name", "gender", "birth_date", "email", "phone"];

/** Dados do cliente pedidos por ao menos um dos parceiros (parceiro sem consult_fields pede todos). */
const fieldsFor = (partners: Partner[]) =>
  new Set(partners.flatMap((p) => p.capabilities.consult_fields ?? ALL_FIELDS) as Field[]);

/** Dados do cliente e aceite do termo, uma vez para os parceiros de Crédito CLT (todos, ou os de `partners`). */
export function CltConsentStep({ onSubmit, partners: given }: { onSubmit: Submit; partners?: Partner[] }) {
  const [loaded, setLoaded] = useState<Partner[] | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => { if (!given) api.listPartners("clt").then(setLoaded, setLoadError); }, [given, reload]);
  const partners = given ?? loaded;

  if (loadError) return <ErrorAlert message={loadError.message} onRetry={() => { setLoadError(null); setReload((n) => n + 1); }} />;
  if (!partners) return <p role="status" className="text-muted">Carregando parceiros…</p>;
  if (!partners.length) return <ErrorAlert message="Nenhum parceiro de Crédito CLT disponível no momento." />;
  return <ConsentForm partners={partners} onSubmit={onSubmit} />;
}

function ConsentForm({ partners, onSubmit }: { partners: Partner[]; onSubmit: Submit }) {
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const fields = useMemo(() => fieldsFor(partners), [partners]);
  const has = (f: Field) => fields.has(f);
  // Valida só o que estes parceiros pedem; o resto do schema fica de fora.
  const active = useMemo(() => schema.pick({ cpf: true, consent: true, ...Object.fromEntries([...fields].map((f) => [f, true])) }), [fields]);

  const { register, handleSubmit, control, setValue, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(active as unknown as typeof schema),
    defaultValues: { cpf: "", name: "", birth_date: "", email: "", phone: "" },
  });
  const [name, cpf] = useWatch({ control, name: ["name", "cpf"] });

  const submit = handleSubmit(async (v) => {
    setSubmitError(null);
    try {
      await onSubmit({
        cpf: onlyDigits(v.cpf), device: deviceInfo(), consent_accepted: v.consent,
        ...(has("name") && { name: v.name.trim() }), ...(has("gender") && { gender: v.gender }),
        ...(has("birth_date") && { birth_date: v.birth_date }), ...(has("email") && { email: v.email }),
        ...(has("phone") && { phone: onlyDigits(v.phone) }),
      }, partners);
    } catch (e) {
      setSubmitError(e instanceof ApiError ? e : new ApiError("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente."));
    }
  });

  const field = (id: keyof typeof errors) => ({
    id,
    className: inputClass,
    "aria-invalid": !!errors[id],
    "aria-describedby": errors[id] ? `${id}-error` : undefined,
  });
  const error = (id: keyof typeof errors) =>
    errors[id] && <p id={`${id}-error`} className={fieldErrorClass}>{errors[id]?.message}</p>;

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      <div className="grid gap-5 sm:grid-cols-2">
        {has("name") && (
          <div className="sm:col-span-2">
            <label htmlFor="name" className={labelClass}>Nome completo do cliente</label>
            <input autoComplete="off" {...field("name")} {...register("name")} />
            {error("name")}
          </div>
        )}
        <div>
          <label htmlFor="cpf" className={labelClass}>CPF</label>
          <input inputMode="numeric" autoComplete="off" placeholder="000.000.000-00" {...field("cpf")}
            {...register("cpf", { onChange: (e) => setValue("cpf", maskCpf(e.target.value)) })} />
          {error("cpf")}
        </div>
        {has("birth_date") && (
          <div>
            <label htmlFor="birth_date" className={labelClass}>Data de nascimento</label>
            <input type="date" {...field("birth_date")} {...register("birth_date")} />
            {error("birth_date")}
          </div>
        )}
        {has("gender") && (
          <div>
            <label htmlFor="gender" className={labelClass}>Sexo</label>
            <select {...field("gender")} {...register("gender")} defaultValue="">
              <option value="" disabled>Selecione…</option>
              <option value="female">Feminino</option>
              <option value="male">Masculino</option>
            </select>
            {error("gender")}
          </div>
        )}
        {has("phone") && (
          <div>
            <label htmlFor="phone" className={labelClass}>Celular</label>
            <input type="tel" inputMode="numeric" autoComplete="off" placeholder="(11) 98765-4321" {...field("phone")}
              {...register("phone", { onChange: (e) => setValue("phone", maskPhone(e.target.value)) })} />
            {error("phone")}
          </div>
        )}
        {has("email") && (
          <div className="sm:col-span-2">
            <label htmlFor="email" className={labelClass}>E-mail</label>
            <input type="email" autoComplete="off" {...field("email")} {...register("email")} />
            {error("email")}
          </div>
        )}
      </div>

      <section aria-labelledby="term-title" className="rounded-md border border-line bg-panel p-4 text-sm">
        <h3 id="term-title" className="font-semibold">Termo de autorização</h3>
        <div className="mt-2 max-h-48 space-y-2 overflow-y-auto pr-2 text-muted focus-visible:outline-2 focus-visible:outline-note" tabIndex={0}>
          <p>
            Eu, {has("name") ? <><strong>{name.trim() || "<nome do cliente>"}</strong>, </> : "titular do "}CPF{" "}
            <strong>{cpf || "<CPF>"}</strong>, autorizo o
            MTE/DATAPREV a disponibilizar as informações abaixo indicadas para apoiar a contratação/simulação de
            empréstimo consignado, a fim de subsidiar a proposta pelo Banco Credor.
          </p>
          <p>
            Informações a serem disponibilizadas: CPF; Matrícula; Inscrição do Empregador (Código e Descrição); Número
            da Inscrição do Empregador; Nome; Sexo (Código e Descrição); Data de Nascimento; Código da Categoria do
            Trabalhador; Elegibilidade (Sim/Não); Valor Total dos Vencimentos; Valor Base da Margem; Valor da Margem
            Disponível; Data de Admissão; Data de Desligamento; Código do Motivo do Desligamento; Pessoa Exposta
            Politicamente (Código e Descrição); Alertas de Afastamento e Aviso Prévio.
          </p>
          <p>
            Este termo autoriza esta Instituição Financeira a consultar as informações acima descritas durante um
            período de 30 dias. Este pedido poderá ser efetuado pela Instituição Financeira em até 45 dias após a
            assinatura deste instrumento.
          </p>
        </div>
        <label className="mt-3 flex min-h-11 cursor-pointer items-start gap-3">
          <input type="checkbox" className="mt-1 size-5 accent-note" aria-invalid={!!errors.consent}
            aria-describedby={errors.consent ? "consent-error" : undefined} {...register("consent")} />
          <span>O cliente leu e aceita o termo de autorização.</span>
        </label>
        {error("consent")}
      </section>

      {submitError && <ErrorAlert message={submitError.message} />}

      <Button type="submit" disabled={isSubmitting} className="w-full sm:w-auto">
        {isSubmitting ? "Enviando…" : "Consultar margem"}
      </Button>
    </form>
  );
}
