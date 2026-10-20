export type ApiRequestOptions = RequestInit & { timeoutMs?: number };

// Bound the entire operation, including reading the response body. Do not retry
// mutations automatically: a disconnected request may already have completed.
export async function boundedRequest<T>(
  options: ApiRequestOptions,
  perform: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const { signal, timeoutMs = 30000 } = options;
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) throw new Error("Invalid request timeout");
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let onAbort: () => void = () => {};
  const cancelled = new Promise<never>((_, reject) => {
    onAbort = () => {
      const reason = signal?.reason ?? new DOMException("Request cancelled", "AbortError");
      controller.abort(reason);
      reject(reason);
    };
    if (signal?.aborted) { onAbort(); return; }
    signal?.addEventListener("abort", onAbort, { once: true });
    timer = setTimeout(() => {
      const error = new Error(`Request timed out after ${timeoutMs / 1000} seconds. The server may still be processing it. Refresh to check its status before trying again.`);
      error.name = "TimeoutError";
      controller.abort(error);
      reject(error);
    }, timeoutMs);
  });
  try {
    return await Promise.race([cancelled, signal?.aborted ? cancelled : perform(controller.signal)]);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}
