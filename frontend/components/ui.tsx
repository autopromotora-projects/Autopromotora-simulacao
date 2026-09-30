import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Button({ variant = "primary", className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" }) {
  const styles = variant === "primary"
    ? "bg-note text-paper hover:bg-note-hover disabled:opacity-50"
    : "border border-line bg-paper text-ink hover:bg-panel";
  return (
    <button
      className={`inline-flex min-h-11 items-center justify-center rounded-md px-5 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-note disabled:cursor-not-allowed ${styles} ${className}`}
      {...props}
    />
  );
}

export function ErrorAlert({ message, onRetry, children }: { message: string; onRetry?: () => void; children?: ReactNode }) {
  return (
    <div role="alert" className="border-l-4 border-alert bg-alert-soft px-4 py-3 text-ink">
      <p className="font-medium">{message}</p>
      {children}
      {onRetry && <Button variant="secondary" className="mt-3" onClick={onRetry}>Tentar novamente</Button>}
    </div>
  );
}

/** Aviso de andamento: "wait" (com indicador girando) ou "warn" (demora). */
export function Notice({ tone, children }: { tone: "wait" | "warn"; children: ReactNode }) {
  return (
    <div className={`flex items-start gap-3 border-l-4 px-4 py-3 ${tone === "wait" ? "border-note bg-note-soft" : "border-warn bg-warn-soft"}`}>
      {tone === "wait" && (
        <span aria-hidden className="mt-0.5 size-5 shrink-0 animate-spin rounded-full border-2 border-note border-t-transparent motion-reduce:animate-none" />
      )}
      <p>{children}</p>
    </div>
  );
}

/** Etapas do fluxo (é uma sequência de verdade, por isso numeradas). */
export function Steps({ titles, current }: { titles: Record<number, string>; current: number }) {
  return (
    <ol className="grid grid-cols-3 gap-3 text-sm" aria-label="Etapas">
      {Object.entries(titles).map(([key, title]) => {
        const n = Number(key);
        return (
          <li key={n} aria-current={current === n ? "step" : undefined}
            className={`border-t-2 pt-2 ${current >= n ? "border-note text-ink" : "border-line text-muted"} ${current === n ? "font-semibold" : ""}`}>
            <span className="font-wide tabular-nums">{n}</span> {title}
          </li>
        );
      })}
    </ol>
  );
}

/** Número de partida da simulação (saldo, margem) com o CPF consultado. */
export function Figure({ label, value, cpf, children }: { label: string; value: string; cpf: string; children?: ReactNode }) {
  return (
    <section aria-label={label} className="border-y border-line py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 className="text-sm text-muted">{label}</h2>
        <p className="text-sm text-muted tabular-nums">CPF {cpf}</p>
      </div>
      <p className="font-wide mt-1 text-3xl font-semibold tabular-nums">{value}</p>
      {children && <p className="mt-1 text-sm text-muted">{children}</p>}
    </section>
  );
}

// Faixa de guilhoché: senoides entrelaçadas, como o traçado de segurança das cédulas.
const GUILLOCHE = Array.from({ length: 9 }, (_, k) => {
  const points = Array.from({ length: 121 }, (_, i) => {
    const x = i * 5;
    const y = 28 + 18 * Math.sin((x / 600) * Math.PI * 6 + (k * Math.PI) / 4.5) * Math.cos((x / 600) * Math.PI * 1.5 + k / 3);
    return `${x},${y.toFixed(1)}`;
  });
  return `M${points.join(" L")}`;
});

/** Comprovante do resultado: valor principal + canhoto picotado com os detalhes. */
export function Receipt({ title, amount, caption, rows }: {
  title: string;
  amount: string;
  caption?: ReactNode;
  rows: readonly (readonly [string, string])[];
}) {
  const filled = rows.filter(([, value]) => value !== "—"); // linha sem valor não informa nada ao cliente
  return (
    <section aria-labelledby="result-title" className="overflow-hidden rounded-md border border-line bg-paper">
      <svg aria-hidden viewBox="0 0 600 56" preserveAspectRatio="none" className="block h-12 w-full bg-note-soft text-note">
        {GUILLOCHE.map((d) => <path key={d} d={d} fill="none" stroke="currentColor" strokeWidth="1" opacity="0.7" />)}
      </svg>
      <div className="px-5 pt-4 pb-5">
        <h2 id="result-title" className="text-sm text-muted">{title}</h2>
        <p className="font-wide text-4xl font-bold tabular-nums text-note sm:text-5xl">{amount}</p>
        {caption && <p className="mt-1 text-lg">{caption}</p>}
      </div>
      <dl className={`grid grid-cols-1 gap-x-8 border-t-2 border-dashed border-line px-5 pt-3 pb-4 text-sm ${filled.length > 3 ? "sm:grid-cols-2" : ""}`}>
        {filled.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-4 border-b border-line/60 py-1.5 last:border-b-0">
            <dt className="text-muted">{label}</dt>
            <dd className="font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export const inputClass =
  "mt-1 block min-h-11 w-full rounded-md border border-line bg-paper px-3 text-base text-ink placeholder:text-muted/70 focus-visible:border-note focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-note aria-invalid:border-alert disabled:opacity-60";
export const labelClass = "block text-sm font-medium";
export const fieldErrorClass = "mt-1 text-sm text-alert";
