import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/Sidebar";
import { setPartnerSession } from "@/lib/api/client";
import { server, url } from "./msw";

vi.mock("next/navigation", () => ({ usePathname: () => "/presenca/clt" }));

const presenca = {
  slug: "presenca", name: "Presença Bank", providers: [], requires_login: true,
  capabilities: { balance_mode: "sync", requires_fee_table: true, min_installments: 6, max_installments: 36 },
};

describe("Sidebar", () => {
  it("mostra Sair só com sessão aberta e encerra a sessão no backend e no navegador", async () => {
    let logoutSession: string | null = null;
    server.use(
      http.get(url("partners"), ({ request }) =>
        HttpResponse.json(new URL(request.url).searchParams.get("product") === "clt" ? [presenca] : [])),
      http.post(url("partners/presenca/logout"), ({ request }) => {
        logoutSession = request.headers.get("X-Partner-Session");
        return HttpResponse.json({});
      }),
    );
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });
    setPartnerSession(null);
    render(<Sidebar />);

    expect(await screen.findByRole("link", { name: "Crédito CLT" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("button", { name: /Sair/ })).toBeNull();

    setPartnerSession("sess-1", "presenca");  // login feito na página
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sair da Presença Bank" }));

    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(logoutSession).toBe("sess-1");
    expect(sessionStorage.getItem("partner-session")).toBeNull();
    vi.unstubAllGlobals();
  });
});
