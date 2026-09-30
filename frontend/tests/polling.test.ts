import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "@/lib/api/client";
import { pollUntil, PollTimeoutError } from "@/lib/polling";
import { server, url } from "./msw";

const ID = "ae371fc1-54f2-469c-9639-d9941f617f5a";
const query = (status: string) => ({
  id: ID, partner: "p1", provider: "x", cpf_masked: "529.***.***-25", status,
  amount: status === "success" ? "100.00" : null, installments: [], error: null,
});

/** Responde com a sequência de status dada (repete o último) e registra o instante de cada chamada. */
function mockStatuses(...statuses: string[]) {
  const calls: number[] = [];
  server.use(http.get(url(`fgts/balance-queries/${ID}`), () => {
    calls.push(Date.now());
    return HttpResponse.json(query(statuses[Math.min(calls.length - 1, statuses.length - 1)]));
  }));
  return calls;
}

const poll = (signal?: AbortSignal) =>
  pollUntil(() => api.getBalanceQuery(ID), (q) => q.status !== "pending", { signal });

beforeEach(() => vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] }));
afterEach(() => vi.useRealTimers());

describe("pollUntil + getBalanceQuery", () => {
  it("espera 3s, aplica backoff de 1,5x e para no primeiro status final", async () => {
    const calls = mockStatuses("pending", "pending", "success");
    const start = Date.now();
    const promise = poll();
    await vi.advanceTimersByTimeAsync(3000 + 4500 + 6750);
    const result = await promise;
    expect(result.status).toBe("success");
    expect(result.amount).toBe(100);
    expect(calls.map((t) => t - start)).toEqual([3000, 7500, 14250]);
  });

  it("limita o intervalo em 10s", async () => {
    const calls = mockStatuses("pending", "pending", "pending", "pending", "pending", "fail");
    const promise = poll();
    await vi.advanceTimersByTimeAsync(60000);
    expect((await promise).status).toBe("fail");
    const gaps = calls.slice(1).map((t, i) => t - calls[i]);
    expect(gaps).toEqual([4500, 6750, 10000, 10000, 10000]);
  });

  it("desiste após 3 minutos", async () => {
    const calls = mockStatuses("pending");
    const promise = poll();
    const assertion = expect(promise).rejects.toBeInstanceOf(PollTimeoutError);
    await vi.advanceTimersByTimeAsync(180000);
    await assertion;
    expect(calls.at(-1)! - calls[0]).toBeLessThanOrEqual(180000);
  });

  it("propaga erro de rede como ApiError NETWORK_ERROR", async () => {
    server.use(http.get(url(`fgts/balance-queries/${ID}`), () => HttpResponse.error()));
    const promise = poll();
    const assertion = expect(promise).rejects.toMatchObject({ code: "NETWORK_ERROR" });
    await vi.advanceTimersByTimeAsync(3000);
    await assertion;
  });

  it("propaga o erro do backend com code e message", async () => {
    server.use(http.get(url(`fgts/balance-queries/${ID}`), () =>
      HttpResponse.json({ error: { code: "NOT_FOUND", message: "Recurso não encontrado." } }, { status: 404 })));
    const promise = poll();
    const assertion = expect(promise).rejects.toEqual(new ApiError("NOT_FOUND", "Recurso não encontrado.", 404));
    await vi.advanceTimersByTimeAsync(3000);
    await assertion;
  });

  it("pode ser cancelado", async () => {
    const calls = mockStatuses("pending");
    const controller = new AbortController();
    const promise = poll(controller.signal);
    const assertion = expect(promise).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(3000);
    controller.abort();
    await assertion;
    await vi.advanceTimersByTimeAsync(30000);
    expect(calls).toHaveLength(1);
  });
});
