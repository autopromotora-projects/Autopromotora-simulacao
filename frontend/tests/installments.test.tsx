import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { SimulationStep } from "@/components/SimulationStep";
import type { BalanceQuery, Partner } from "@/lib/api/schemas";
import { initialSelection, toggleInstallment } from "@/lib/installments";
import { server, url } from "./msw";

const limits = { min: 2, max: 4 };

describe("toggleInstallment", () => {
  it("desmarca enquanto houver mais que o mínimo", () => {
    expect(toggleInstallment([0, 1, 2], 1, limits)).toEqual([0, 2]);
  });
  it("não desmarca abaixo do mínimo de 2", () => {
    expect(toggleInstallment([0, 2], 0, limits)).toEqual([0, 2]);
  });
  it("marca mantendo a ordem e respeita o máximo", () => {
    expect(toggleInstallment([0, 2], 1, limits)).toEqual([0, 1, 2]);
    expect(toggleInstallment([0, 1, 2, 3], 4, limits)).toEqual([0, 1, 2, 3]);
  });
  it("seleção inicial marca todas, até o máximo", () => {
    expect(initialSelection(3, limits)).toEqual([0, 1, 2]);
    expect(initialSelection(6, limits)).toEqual([0, 1, 2, 3]);
  });
});

const partner: Partner = {
  slug: "p1", name: "Parceiro", providers: [{ slug: "x", name: "Banco X" }], requires_login: false, login_fields: [], login_labels: { login: "Login", senha: "Senha" },
  capabilities: { balance_mode: "webhook", requires_fee_table: true, min_installments: 2, max_installments: 10 },
};
const query: BalanceQuery = {
  id: "q1", partner: "p1", provider: "x", cpf_masked: "529.***.***-25", status: "success", amount: 600, error: null,
  installments: [
    { due_date: "2027-06-01", amount: 300 },
    { due_date: "2028-06-01", amount: 200 },
    { due_date: "2029-06-01", amount: 100 },
  ],
};

describe("SimulationStep — mínimo de parcelas", () => {
  it("começa com todas marcadas e trava ao chegar em 2; a simulação envia só as marcadas", async () => {
    let sent: unknown;
    server.use(
      http.get(url("fgts/fee-tables"), () => HttpResponse.json([
        { id: "t1", label: "Normal", monthly_rate: "1.8", annual_rate: "23.87", is_default: false },
        { id: "t2", label: "Padrão", monthly_rate: "1.99", annual_rate: "26.69", is_default: true },
      ])),
      http.post(url("fgts/simulations"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          id: "s1", available_balance: "431.51", emission_amount: "433.16", iof: "1.65", tc: "0.00", cet: "2.0",
          annual_cet: "26.87", monthly_rate: "1.99", total_balance: "500.00", total_installments: 2,
        });
      }),
    );
    const user = userEvent.setup();
    render(<SimulationStep query={query} partner={partner} onRestart={() => {}} />);

    const boxes = within(screen.getByRole("group", { name: "Parcelas a antecipar" })).getAllByRole("checkbox");
    expect(boxes.map((b) => (b as HTMLInputElement).checked)).toEqual([true, true, true]);

    await user.click(boxes[2]);
    expect(boxes[2]).not.toBeChecked();
    expect(boxes[0]).toBeDisabled();
    expect(boxes[1]).toBeDisabled();
    expect(screen.getByText(/Mínimo de 2 parcelas/)).toBeInTheDocument();

    await user.click(boxes[0]); // desabilitado: não muda
    expect(boxes[0]).toBeChecked();

    expect(await screen.findByRole("option", { name: /Padrão/ })).toHaveProperty("selected", true);
    await user.click(screen.getByRole("button", { name: "Simular" }));

    expect(await screen.findByText("Valor líquido a receber")).toBeInTheDocument();
    expect(screen.getByText(/431,51/)).toBeInTheDocument();
    expect(sent).toEqual({
      balance_query_id: "q1", fee_table_id: "t2", target_amount: 0,
      installments: [{ due_date: "2027-06-01", amount: 300 }, { due_date: "2028-06-01", amount: 200 }],
    });
  });

  it("avisa quando o saldo tem menos parcelas que o mínimo", () => {
    render(<SimulationStep query={{ ...query, installments: query.installments.slice(0, 1) }}
      partner={{ ...partner, capabilities: { ...partner.capabilities, requires_fee_table: false } }} onRestart={() => {}} />);
    expect(screen.getByRole("alert")).toHaveTextContent("pelo menos 2 parcelas");
    expect(screen.getByRole("button", { name: "Simular" })).toBeDisabled();
  });
});
