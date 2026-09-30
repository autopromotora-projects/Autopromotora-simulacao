import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { CltConsentStep } from "@/components/CltConsentStep";
import { CltSimulationStep, installmentOptions } from "@/components/CltSimulationStep";
import type { CltFeeTable, Consult } from "@/lib/api/schemas";
import { deviceInfo } from "@/lib/device";
import { maskPhone } from "@/lib/format";
import { server, url } from "./msw";

const limits = { installments_min: 6, installments_max: 24, value_min: 800, value_max: 25000 };
const table = (options: number[]): CltFeeTable => ({
  id: "t", label: "t", monthly_rate: 3.49, annual_rate: null, is_default: false, installment_options: options,
});

describe("installmentOptions", () => {
  it("cruza os prazos da tabela com a faixa do cliente", () => {
    expect(installmentOptions(table([6, 12, 36]), limits)).toEqual([6, 12]);
  });
  it("sem prazos na tabela, usa a faixa inteira", () => {
    expect(installmentOptions(table([]), { ...limits, installments_min: 6, installments_max: 8 })).toEqual([6, 7, 8]);
  });
});

describe("helpers", () => {
  it.each([["11", "11"], ["119876", "(11) 9876"], ["11987654321", "(11) 98765-4321"], ["1133334444", "(11) 3333-4444"]])(
    "maskPhone %s -> %s", (input, expected) => expect(maskPhone(input)).toBe(expected));

  it("deviceInfo", () => {
    expect(deviceInfo("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36"))
      .toEqual({ os: "Android", model: "Chrome", name: "Chrome em Android", type: "mobile" });
  });
});

const consult: Consult = {
  id: "c1", partner: "v8", provider: "qi", cpf_masked: "529.***.***-25", status: "success", available_margin: 350,
  limits, error: null,
};

describe("CltSimulationStep", () => {
  it("envia prazo da tabela dentro da faixa e só o valor escolhido", async () => {
    let sent: unknown;
    server.use(
      http.get(url("clt/fee-tables"), () => HttpResponse.json([
        { id: "t1", label: "clt-padrao", monthly_rate: "3.49", annual_rate: null, is_default: false,
          installment_options: [6, 12, 18, 24, 36] },
      ])),
      http.post(url("clt/simulations"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          id: "s1", installments: 12, first_due_date: "2026-11-10", installment_value: "103.42",
          disbursed_amount: "1000.00", operation_amount: "1241.04", issue_amount: "1016.50", iof: "16.50", cet: "3.84",
          monthly_rate: "3.49",
        });
      }),
    );
    const user = userEvent.setup();
    render(<CltSimulationStep consult={consult} onRestart={() => {}} />);

    const prazo = await screen.findByRole("combobox", { name: "Prazo" });
    expect([...(prazo as HTMLSelectElement).options].map((o) => o.value)).toEqual(["6", "12", "18", "24"]);
    await user.selectOptions(prazo, "12");
    await user.click(screen.getByRole("radio", { name: "Valor da parcela" }));
    await user.type(screen.getByRole("textbox", { name: "Valor da parcela" }), "103,42");
    await user.click(screen.getByRole("button", { name: "Simular" }));

    expect(await screen.findByText("Valor liberado")).toBeInTheDocument();
    expect(screen.getByText(/1\.000,00/)).toBeInTheDocument();
    expect(sent).toEqual({ consult_id: "c1", fee_table_id: "t1", installments: 12, disbursed_amount: null,
      installment_value: 103.42 });
  });
});

describe("CltConsentStep", () => {
  it("exige o aceite do termo e envia os dados normalizados", async () => {
    let sent: Record<string, unknown> | undefined;
    server.use(
      http.get(url("partners"), () => HttpResponse.json([{
        slug: "v8", name: "V8 Digital", providers: [{ slug: "qi", name: "QI Tech" }],
        capabilities: { balance_mode: "webhook", requires_fee_table: true, min_installments: 6, max_installments: 24 },
      }])),
      http.post(url("clt/consults"), async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: "c1", status: "pending" }, { status: 202 });
      }),
    );
    const user = userEvent.setup();
    let consultId = "";
    render(<CltConsentStep partner="v8" onSubmit={(id) => { consultId = id; }} />);

    await user.type(await screen.findByLabelText("Nome completo do cliente"), "Maria da Silva");
    await user.type(screen.getByLabelText("CPF"), "52998224725");
    await user.type(screen.getByLabelText("Data de nascimento"), "1990-01-31");
    await user.selectOptions(screen.getByLabelText("Sexo"), "female");
    await user.type(screen.getByLabelText("Celular"), "11987654321");
    await user.type(screen.getByLabelText("E-mail"), "maria@example.com");
    expect(screen.getByText(/Maria da Silva/, { selector: "strong" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Consultar margem" }));
    expect(await screen.findByText("O cliente precisa aceitar o termo para continuar.")).toBeInTheDocument();
    expect(sent).toBeUndefined();

    await user.click(screen.getByRole("checkbox", { name: /aceita o termo/ }));
    await user.click(screen.getByRole("button", { name: "Consultar margem" }));
    await waitFor(() => expect(consultId).toBe("c1"));
    expect(sent).toMatchObject({
      partner: "v8", provider: "qi", cpf: "52998224725", name: "Maria da Silva", gender: "female",
      birth_date: "1990-01-31", email: "maria@example.com", phone: "11987654321", consent_accepted: true,
    });
    expect(sent!.device).toHaveProperty("type");
  });

  it("parceiro com login pede as credenciais ao entrar e envia a sessão nas chamadas", async () => {
    sessionStorage.clear();
    let sessionHeader: string | null = null;
    server.use(
      http.get(url("partners"), () => HttpResponse.json([{
        slug: "presenca", name: "Presença Bank", providers: [], requires_login: true,
        capabilities: { balance_mode: "sync", requires_fee_table: true, min_installments: 6, max_installments: 36 },
      }])),
      http.post(url("partners/presenca/login"), async ({ request }) => {
        const body = (await request.json()) as { senha: string };
        return body.senha === "errada"
          ? HttpResponse.json({ error: { code: "PARTNER_AUTH_ERROR", message: "Login ou senha da Presença inválidos." } }, { status: 502 })
          : HttpResponse.json({ session: "sess-1" });
      }),
      http.post(url("clt/consults"), ({ request }) => {
        sessionHeader = request.headers.get("X-Partner-Session");
        return HttpResponse.json({ id: "c1", status: "success" }, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    render(<CltConsentStep partner="presenca" onSubmit={() => {}} />);

    await user.type(await screen.findByLabelText("Login"), "corretor");
    await user.type(screen.getByLabelText("Senha"), "errada");
    await user.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByText("Login ou senha da Presença inválidos.")).toBeInTheDocument();

    await user.clear(screen.getByLabelText("Senha"));
    await user.type(screen.getByLabelText("Senha"), "certa");
    await user.click(screen.getByRole("button", { name: "Entrar" }));

    await user.type(await screen.findByLabelText("Nome completo do cliente"), "Maria da Silva");
    await user.type(screen.getByLabelText("CPF"), "52998224725");
    await user.type(screen.getByLabelText("Data de nascimento"), "1990-01-31");
    await user.selectOptions(screen.getByLabelText("Sexo"), "female");
    await user.type(screen.getByLabelText("Celular"), "11987654321");
    await user.type(screen.getByLabelText("E-mail"), "maria@example.com");
    await user.click(screen.getByRole("checkbox", { name: /aceita o termo/ }));
    await user.click(screen.getByRole("button", { name: "Consultar margem" }));
    await waitFor(() => expect(sessionHeader).toBe("sess-1"));
  });
});
