// Orientação ao usuário escolhida pelo error.code normalizado do backend, nunca pelo texto do banco.
export interface Guidance {
  title: string;
  steps: string[];
}

export function guidanceFor(code: string | undefined, providerName: string | null): Guidance | null {
  const institution = providerName ?? "a instituição financeira";
  switch (code) {
    case "CLIENT_NOT_AUTHORIZED":
      return {
        title: "O cliente precisa autorizar a consulta no app FGTS",
        steps: [
          "Abra o aplicativo FGTS no celular.",
          "Em “Saque-Aniversário”, faça a adesão (caso ainda não tenha feito).",
          `Em “Autorizar bancos a consultarem seu FGTS”, autorize ${institution}.`,
          "Volte aqui e toque em “Consultar novamente”.",
        ],
      };
    case "INSUFFICIENT_BALANCE":
      return {
        title: "Saldo insuficiente para antecipação",
        steps: ["Confira no app FGTS se há saldo disponível para o Saque-Aniversário."],
      };
    case "PARTNER_UNAVAILABLE":
      return { title: "Instabilidade no banco", steps: ["Aguarde alguns minutos e consulte novamente."] };
    default:
      return null;
  }
}
