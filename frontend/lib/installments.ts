export interface Limits {
  min: number;
  max: number;
}

/** Por padrão todas as parcelas marcadas (respeitando o máximo do parceiro). */
export const initialSelection = (count: number, { max }: Limits) =>
  Array.from({ length: Math.min(count, max) }, (_, i) => i);

/** Marca/desmarca a parcela `index` sem violar min/max. Retorna a seleção ordenada. */
export function toggleInstallment(selected: number[], index: number, { min, max }: Limits): number[] {
  if (selected.includes(index)) {
    return selected.length <= min ? selected : selected.filter((i) => i !== index);
  }
  return selected.length >= max ? selected : [...selected, index].sort((a, b) => a - b);
}
