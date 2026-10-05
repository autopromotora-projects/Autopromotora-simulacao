import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { QueryStep } from "@/components/QueryStep";
import { isLoggedIn, setPartnerSession } from "@/lib/api/client";
import { server, url } from "./msw";

describe("login do parceiro na página", () => {
  it("FGTS da V8 pede login e senha, os campos extras só no primeiro acesso, e reaproveita a sessão já aberta em outro parceiro", async () => {
    sessionStorage.clear();
    setPartnerSession("sess-1", "presenca");
    let loginHeader: string | null = null;
    let loginBody: unknown = null;
    server.use(
      http.get(url("partners"), () => HttpResponse.json([{
        slug: "v8", name: "V8 Digital", providers: [], requires_login: true,
        login_fields: [{ name: "client_id", label: "Client ID" }, { name: "audience", label: "Audience" }],
        capabilities: { balance_mode: "webhook", requires_fee_table: true, min_installments: 1, max_installments: 10 },
      }])),
      http.post(url("partners/v8/login"), async ({ request }) => {
        loginHeader = request.headers.get("X-Partner-Session");
        loginBody = await request.json();
        if (!(loginBody as Record<string, string>).client_id) {
          return HttpResponse.json({ error: { code: "LOGIN_FIELDS_REQUIRED", message: "Primeiro acesso" } }, { status: 400 });
        }
        return HttpResponse.json({ session: "sess-1" });
      }),
    );
    const user = userEvent.setup();
    render(<QueryStep partner="v8" onSubmit={async () => {}} />);

    await user.type(await screen.findByLabelText("Login"), "corretor@x.com");
    await user.type(screen.getByLabelText("Senha"), "certa");
    expect(screen.queryByLabelText("Client ID")).not.toBeInTheDocument();  // primeiro só login e senha
    await user.click(screen.getByRole("button", { name: "Entrar" }));
    await user.type(await screen.findByLabelText("Client ID"), "cid");
    await user.type(screen.getByLabelText("Audience"), "aud");
    await user.click(screen.getByRole("button", { name: "Entrar" }));

    expect(await screen.findByLabelText("CPF do cliente")).toBeInTheDocument();
    await waitFor(() => expect(loginHeader).toBe("sess-1"));
    expect(loginBody).toEqual({ login: "corretor@x.com", senha: "certa", client_id: "cid", audience: "aud" });
    expect(isLoggedIn("v8") && isLoggedIn("presenca")).toBe(true);

    setPartnerSession(null, "v8");  // sair da V8 mantém a Presença
    expect(isLoggedIn("v8")).toBe(false);
    expect(isLoggedIn("presenca")).toBe(true);
  });

  it("usa os rótulos de login e senha do parceiro", async () => {
    sessionStorage.clear();
    server.use(http.get(url("partners"), () => HttpResponse.json([{
      slug: "unno", name: "Unno", providers: [], requires_login: true,
      login_labels: { login: "Client ID", senha: "Client Secret" },
      capabilities: { balance_mode: "polling", requires_fee_table: false, min_installments: 1, max_installments: 10 },
    }])));
    render(<QueryStep partner="unno" onSubmit={async () => {}} />);
    expect(await screen.findByLabelText("Client ID")).toBeInTheDocument();
    expect(screen.getByLabelText("Client Secret")).toHaveAttribute("type", "password");
  });
});
