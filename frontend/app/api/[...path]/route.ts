// BFF: o navegador só fala com este handler. Ele injeta X-Internal-Api-Key e repassa ao Django.
// Só as rotas do contrato passam (allowlist); o resto é 404.
const UUID = "[0-9a-fA-F-]{36}";
const ALLOWED: [string, RegExp][] = [
  ["GET", /^partners$/],
  ["POST", /^partners\/[a-z0-9-]+\/(login|logout)$/],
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
  const { search } = new URL(request.url);
  try {
    const res = await fetch(`${process.env.BACKEND_URL}/api/${path}/${search}`, {
      method: request.method,
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Api-Key": process.env.INTERNAL_API_KEY ?? "",
        // Id opaco da sessão do parceiro (login feito na página); o token do parceiro fica no backend.
        "X-Partner-Session": request.headers.get("X-Partner-Session") ?? "",
      },
      body: request.method === "POST" ? await request.text() : undefined,
      cache: "no-store",
    });
    return new Response(res.body, {
      status: res.status,
      headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/json" },
    });
  } catch {
    return error("BACKEND_UNAVAILABLE", "Serviço indisponível no momento. Tente novamente em instantes.", 502);
  }
}

export { handle as GET, handle as POST };
