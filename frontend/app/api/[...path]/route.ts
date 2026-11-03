import { cookies } from "next/headers";

// BFF: o navegador só fala com este handler. Ele injeta X-Internal-Api-Key e repassa ao Django.
// Só as rotas do contrato passam (allowlist); o resto é 404.
// A sessão do operador fica num cookie httpOnly (o JavaScript da página não a vê) e vai ao Django em X-Operator-Session.
const COOKIE = "operator_session";
const UUID = "[0-9a-fA-F-]{36}";
const ALLOWED: [string, RegExp][] = [
  ["GET", /^partners$/],
  ["POST", /^auth\/(login|logout)$/],
  ["GET", /^auth\/me$/],
  ["POST", /^auth\/partners\/[a-z0-9-]+$/],
  ["POST", /^fgts\/balance-queries$/],
  ["GET", new RegExp(`^fgts/balance-queries/${UUID}$`)],
  ["POST", new RegExp(`^fgts/balance-queries/${UUID}/refresh$`)],
  ["GET", /^fgts\/fee-tables$/],
  ["POST", /^fgts\/simulations$/],
  ["POST", /^clt\/consults$/],
  ["GET", new RegExp(`^clt/consults/${UUID}$`)],
  ["GET", /^clt\/fee-tables$/],
  ["POST", /^clt\/simulations$/],
];

const error = (code: string, message: string, status: number) =>
  Response.json({ error: { code, message } }, { status });

async function handle(request: Request, ctx: RouteContext<"/api/[...path]">) {
  const path = (await ctx.params).path.join("/");
  if (!ALLOWED.some(([method, re]) => method === request.method && re.test(path))) {
    return error("NOT_FOUND", "Rota não encontrada.", 404);
  }
  const { search, protocol } = new URL(request.url);
  const jar = await cookies();
  try {
    const res = await fetch(`${process.env.BACKEND_URL}/api/${path}/${search}`, {
      method: request.method,
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Api-Key": process.env.INTERNAL_API_KEY ?? "",
        "X-Operator-Session": jar.get(COOKIE)?.value ?? "",
      },
      body: request.method === "POST" ? await request.text() : undefined,
      cache: "no-store",
    });
    if (path === "auth/logout") jar.delete(COOKIE);
    if (path === "auth/login" && res.ok) {
      const { session } = await res.json();
      const https = protocol === "https:" || request.headers.get("x-forwarded-proto") === "https";
      jar.set(COOKIE, session, { httpOnly: true, sameSite: "strict", secure: https, path: "/", maxAge: 12 * 3600 });
      return Response.json({});
    }
    return new Response(res.body, {
      status: res.status,
      headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/json" },
    });
  } catch {
    return error("BACKEND_UNAVAILABLE", "Serviço indisponível no momento. Tente novamente em instantes.", 502);
  }
}

export { handle as GET, handle as POST };
