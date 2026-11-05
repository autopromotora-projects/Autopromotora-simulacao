import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { CltConsentStep } from "@/components/CltConsentStep";
import { deviceInfo } from "@/lib/device";
import { maskPhone } from "@/lib/format";
import { server, url } from "./msw";

describe("helpers", () => {
  it.each([["11", "11"], ["119876", "(11) 9876"], ["11987654321", "(11) 98765-4321"], ["1133334444", "(11) 3333-4444"]])(
    "maskPhone %s -> %s", (input, expected) => expect(maskPhone(input)).toBe(expected));

  it("deviceInfo", () => {
    expect(deviceInfo("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36"))
      .toEqual({ os: "Android", model: "Chrome", name: "Chrome em Android", type: "mobile" });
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
    );
    const user = userEvent.setup();
    let partners: unknown[] = [];
    render(<CltConsentStep onSubmit={async (data, list) => { sent = data; partners = list; }} />);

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
    await waitFor(() => expect(partners).toHaveLength(1));
    expect(sent).toMatchObject({
      cpf: "52998224725", name: "Maria da Silva", gender: "female",
      birth_date: "1990-01-31", email: "maria@example.com", phone: "11987654321", consent_accepted: true,
    });
    expect(sent!.device).toHaveProperty("type");
  });
});

describe("CltConsentStep com um banco só", () => {
  it("mostra e envia só os campos que o banco pede", async () => {
    let sent: Record<string, unknown> | undefined;
    const lotus = {
      slug: "lotus", name: "Lotus Mais", providers: [],
      capabilities: { balance_mode: "polling" as const, requires_fee_table: true, min_installments: 1, max_installments: 48,
        consult_fields: ["name", "birth_date", "phone"] },
    };
    const user = userEvent.setup();
    render(<CltConsentStep partners={[lotus]} onSubmit={async (data) => { sent = data; }} />);

    expect(screen.queryByLabelText("E-mail")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Sexo")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Nome completo do cliente"), "Maria da Silva");
    await user.type(screen.getByLabelText("CPF"), "52998224725");
    await user.click(screen.getByRole("checkbox", { name: /aceita o termo/ }));
    await user.click(screen.getByRole("button", { name: "Consultar margem" }));
    expect(await screen.findByText("Informe a data de nascimento.")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Data de nascimento"), "1990-01-31");
    await user.type(screen.getByLabelText("Celular"), "11987654321");
    await user.click(screen.getByRole("button", { name: "Consultar margem" }));
    await waitFor(() => expect(sent).toBeDefined());
    expect(Object.keys(sent!).sort()).toEqual(["birth_date", "consent_accepted", "cpf", "device", "name", "phone"]);
  });
});
