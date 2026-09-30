const brlFormat = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const pctFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const brl = (value: number | null) => (value === null ? "—" : brlFormat.format(value));

/** Taxas já vêm em percentual do backend (1.8 = 1,8%). */
export const pct = (value: number | null) => (value === null ? "—" : `${pctFormat.format(value)}%`);

/** "2027-06-01" -> "01/06/2027" sem passar por Date (evita erro de fuso). */
export const dateBR = (iso: string) => iso.slice(0, 10).split("-").reverse().join("/");

/** Máscara progressiva: 11987654321 -> (11) 98765-4321; 1133334444 -> (11) 3333-4444 */
export function maskPhone(value: string): string {
  const d = value.replace(/\D/g, "").slice(0, 11);
  if (d.length <= 2) return d;
  const split = d.length === 11 ? 7 : 6;
  return `(${d.slice(0, 2)}) ${d.slice(2, split)}${d.length > split ? `-${d.slice(split)}` : ""}`;
}
