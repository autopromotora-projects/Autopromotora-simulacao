// Produtos com página própria por parceiro: /<parceiro>/<produto>.
export const PRODUCTS = [
  { slug: "fgts", label: "Saque-Aniversário FGTS", title: "Simulação Saque-Aniversário FGTS" },
  { slug: "clt", label: "Crédito CLT", title: "Simulação Crédito Privado CLT" },
] as const;

export type ProductSlug = (typeof PRODUCTS)[number]["slug"];
