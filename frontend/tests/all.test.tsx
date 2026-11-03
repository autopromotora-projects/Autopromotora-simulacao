import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { AllFgtsWizard } from "@/components/AllPartners";
import { server, url } from "./msw";

const caps = { balance_mode: "sync", requires_fee_table: false, min_installments: 1, max_installments: 10 };
const partner = (slug: string, name: string, providers: { slug: string; name: string }[] = []) => ({ slug, name, providers, capabilities: caps });

describe("AllFgtsWizard", () => {
  it("consulta cada instituição de cada parceiro e destaca o banco aprovado", async () => {
    const created: string[] = [];
    server.use(
      http.get(url("partners"), () => HttpResponse.json([
        partner("unno", "Unno"), partner("v8", "V8", [{ slug: "qi", name: "QI" }, { slug: "bms", name: "BMS" }]),
      ])),
      http.post(url("fgts/balance-queries"), async ({ request }) => {
        const { partner: slug, provider } = await request.json() as { partner: string; provider: string | null };
        created.push(provider ? `${slug}:${provider}` : slug);
        return HttpResponse.json({ id: slug, status: slug === "unno" ? "success" : "fail" });
      }),
      http.get(url("fgts/balance-queries/:id"), ({ params }) => HttpResponse.json(params.id === "unno"
        ? { id: "unno", partner: "unno", provider: null, cpf_masked: "x", status: "success", amount: "4000",
            installments: [{ due_date: "2027-04-01", amount: "2000" }, { due_date: "2028-04-01", amount: "2000" }], error: null }
        : { id: "v8", partner: "v8", provider: null, cpf_masked: "x", status: "fail", amount: null, installments: [],
            error: { code: "INSUFFICIENT_BALANCE", message: "Sem saldo." } })),
      http.post(url("fgts/simulations"), () => HttpResponse.json({
        id: "s1", available_balance: "3400.00", emission_amount: null, iof: null, tc: null, cet: null, annual_cet: null,
        monthly_rate: null, total_balance: "4200.00", total_installments: 2, bank: "J17",
      })),
    );
    const user = userEvent.setup();
    render(<AllFgtsWizard />);
    await user.type(await screen.findByLabelText("CPF do cliente"), "52998224725");
    await user.click(screen.getByRole("button", { name: "Consultar em todos os parceiros" }));

    expect(await screen.findByText("Melhor oferta · J17")).toBeInTheDocument();
    expect(await screen.findAllByText("Sem saldo.")).toHaveLength(2);
    expect(created.sort()).toEqual(["unno", "v8:bms", "v8:qi"]);
  });
});
