import { useEffect, useState } from "react";
import { api, ApiError } from "./api";

type Costs = {
  total_cost: string | number | null;
  request_count: number;
  uncached_input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  by_provider: Record<string, string | number | null>;
};
const money = (value: string | number | null) => value === null ? "Unknown" : `$${Number(value).toFixed(4)}`;
export function validateCosts(value: unknown): Costs {
  if (!value || typeof value !== "object") throw new Error("Invalid token cost response");
  const costs = value as Costs;
  const validMoney = (v: unknown) => v === null || ((typeof v === "number" || (typeof v === "string" && v.trim() !== "")) && Number.isFinite(Number(v)) && Number(v) >= 0);
  if (!validMoney(costs.total_cost) || ![costs.request_count, costs.uncached_input_tokens, costs.cached_input_tokens, costs.output_tokens].every(v => Number.isSafeInteger(v) && v >= 0) ||
      !costs.by_provider || typeof costs.by_provider !== "object" || Array.isArray(costs.by_provider) || !Object.values(costs.by_provider).every(validMoney)) {
    throw new Error("Invalid token cost response");
  }
  return costs;
}

export default function TokenCosts({ refreshKey }: { refreshKey: number }) {
  const [costs, setCosts] = useState<Costs | null>(null);
  const [message, setMessage] = useState("Loading token costs…");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setCosts(null); setMessage("Loading token costs…");
    api<unknown>("/api/v1/costs/summary", { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) { setCosts(validateCosts(value)); setMessage(""); } })
      .catch(reason => {
        if (controller.signal.aborted) return;
        setMessage(reason instanceof ApiError && reason.status === 404
          ? "Token cost tracking is not available on this deployment. Costs are unknown."
          : reason instanceof ApiError && [401, 403].includes(reason.status)
            ? "Sign in with permission to view token costs."
            : "Token costs could not be loaded. Costs are unknown; try again.");
      });
    return () => controller.abort();
  }, [refreshKey, retry]);
  return <section className="calibration-section token-cost-section" aria-label="AI token costs" data-help="Recorded provider requests and token costs across the system, independent of the current call filters. Unknown costs are not zero." tabIndex={0}>
    <div className="analytics-heading"><div><h2>AI token costs</h2><p>All recorded requests across providers; independent of dashboard filters.</p></div></div>
    {costs ? <>
      <dl className="cost-summary">
        <div><dt>Recorded API cost</dt><dd>{money(costs.total_cost)}</dd></div>
        <div><dt>Recorded requests</dt><dd>{costs.request_count.toLocaleString()}</dd></div>
        <div><dt>Input tokens · uncached</dt><dd>{costs.uncached_input_tokens.toLocaleString()}</dd></div>
        <div><dt>Cached input tokens</dt><dd>{costs.cached_input_tokens.toLocaleString()}</dd></div>
        <div><dt>Output tokens</dt><dd>{costs.output_tokens.toLocaleString()}</dd></div>
      </dl>
      <p>{Object.keys(costs.by_provider).length
        ? Object.entries(costs.by_provider).map(([provider, cost]) => `${provider}: ${money(cost)}`).join(" · ")
        : costs.request_count === 0 ? "No recorded requests yet." : "Provider totals unavailable."}</p>
    </> : <div className="cost-empty" role="status"><p>{message}</p>
      {message !== "Loading token costs…" && <button className="secondary" onClick={() => setRetry(value => value + 1)}>Retry token costs</button>}
    </div>}
  </section>;
}
