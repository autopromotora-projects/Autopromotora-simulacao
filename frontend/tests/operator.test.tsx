import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { OperatorGate } from "@/components/OperatorGate";
import { server, url } from "./msw";

const bank = (slug: string, name: string, connected: boolean) => ({
  slug, name, connected, login_labels: { login: "Login", senha: "Senha" }, login_fields: [],
});

describe("OperatorGate", () => {
  it("primeiro acesso: cria a senha, conecta um banco e pula o outro", async () => {
    let loggedIn = false;
    const saved: string[] = [];
    server.use(
      http.get(url("auth/me"), () => loggedIn
        ? HttpResponse.json({ cpf_masked: "529.***.***-25", partners: [bank("v8", "V8", saved.includes("v8")), bank("unno", "Unno", false)] })
        : HttpResponse.json({ error: { code: "NOT_LOGGED_IN", message: "Entre no sistema." } }, { status: 401 })),
      http.post(url("auth/login"), async ({ request }) => {
        const body = await request.json() as { create: boolean };
        if (!body.create) return HttpResponse.json({ error: { code: "OPERATOR_NOT_FOUND", message: "Primeiro acesso." } }, { status: 404 });
        loggedIn = true;
        return HttpResponse.json({});
      }),
      http.post(url("auth/partners/:slug"), ({ params }) => { saved.push(String(params.slug)); return HttpResponse.json({}); }),
    );
    const user = userEvent.setup();
    render(<OperatorGate><p>sistema</p></OperatorGate>);

    await user.type(await screen.findByLabelText("Seu CPF"), "52998224725");
    await user.type(screen.getByLabelText("Senha"), "senha-boa-1");
    await user.click(screen.getByRole("button", { name: "Entrar" }));
    await user.type(await screen.findByLabelText("Confirme a senha"), "senha-boa-1");
    await user.click(screen.getByRole("button", { name: "Criar e entrar" }));

    const [v8] = await screen.findAllByRole("button", { name: "Entrar" });
    await user.click(v8);
    await user.type(screen.getByLabelText("Login"), "ops");
    await user.type(screen.getByLabelText("Senha"), "pw");
    await user.click(screen.getByRole("button", { name: "Salvar login no V8" }));
    expect(await screen.findByText("Conectado")).toBeInTheDocument();
    expect(saved).toEqual(["v8"]);

    await user.click(screen.getByRole("button", { name: "Continuar sem os bancos sem login" }));
    expect(screen.getByText("sistema")).toBeInTheDocument();
  });
});
