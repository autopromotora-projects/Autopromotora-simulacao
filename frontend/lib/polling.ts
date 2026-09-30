export class PollTimeoutError extends Error {}

export interface PollOptions {
  initialDelayMs?: number;
  maxDelayMs?: number;
  factor?: number;
  timeoutMs?: number;
  signal?: AbortSignal;
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason);
    }, { once: true });
  });

/**
 * Chama `fetchFn` após 3s, depois com backoff (×1,5) até 10s entre chamadas, até `isDone`.
 * Lança PollTimeoutError após `timeoutMs` (3 min). Erros de `fetchFn` são propagados.
 */
export async function pollUntil<T>(
  fetchFn: () => Promise<T>,
  isDone: (value: T) => boolean,
  { initialDelayMs = 3000, maxDelayMs = 10000, factor = 1.5, timeoutMs = 180000, signal }: PollOptions = {},
): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let delay = initialDelayMs;
  while (true) {
    if (Date.now() + delay > deadline) throw new PollTimeoutError();
    await sleep(delay, signal);
    signal?.throwIfAborted();
    const value = await fetchFn();
    if (isDone(value)) return value;
    delay = Math.min(delay * factor, maxDelayMs);
  }
}
