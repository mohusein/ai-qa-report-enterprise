import { useEffect, useState } from "react";
import { api } from "./api";
type Projection = {
  category: string; sample_calls: number;
  grading_cost_per_call: string | null; total_cost_per_call: string | null;
  grading_calls_affordable: number | null; total_calls_affordable: number | null;
  grading_zero_api_cost: boolean; total_zero_api_cost: boolean;
};
type Measured = { calls: number; requests: number; cost: string | null; cost_per_call: string | null; calls_affordable: number | null; zero_api_cost: boolean; uncached_input_tokens: number; cached_input_tokens: number; output_tokens: number };
type Budget = { balance: string; categories: Projection[]; measured_grading: Measured };
type Settings = { cached_input_rate?: string | null; input_rate: string | null; output_rate: string | null; prompt_tokens_per_call: number; output_tokens_per_call: number };
const usd = (value: string | null, divisor = 1) => value === null ? "Unavailable" : `$${(Number(value) / divisor).toFixed(9)}`;
const capacity = (count: number | null, free: boolean) => free ? "No API cost limit" : count === null ? "Unavailable" : count.toLocaleString();
const labels: Record<string, string> = { short: "Short · 5–10 min", medium: "Medium · 15–under 30 min", long: "Long · 30–60 min" };
export default function GradingBudget({ settings, model, refreshKey }: { settings: Settings; model: string; refreshKey: unknown }) {
  const [balance, setBalance] = useState("");
  const [result, setResult] = useState<Budget | null>(null);
  const [error, setError] = useState("");
  const valid = balance.trim() !== "" && Number.isFinite(Number(balance)) && Number(balance) >= 0 && Number(balance) <= 1e9;
  useEffect(() => {
    setResult(null); setError("");
    if (!valid) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      api<Budget>(`/api/v1/development/budget?${new URLSearchParams({ balance })}`, { signal: controller.signal })
        .then(value => { if (!controller.signal.aborted) setResult(value); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Budget unavailable"); });
    }, 400);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [balance, valid, refreshKey]);
  return <section aria-label="Grading cost and balance calculator" className="grading-budget">
    <h3>Grading cost and account capacity</h3>
    <p>Model: <strong>{model}</strong>. USD rates:</p>
    <div className="budget-table"><table>
      <thead><tr><th>Token type</th><th>Per token</th><th>Per 1,000 tokens</th><th>Per 1 million tokens</th></tr></thead>
      <tbody>{[["Input · uncached", settings.input_rate], ["Input · cached", settings.cached_input_rate ?? null], ["Output · including reasoning", settings.output_rate]].map(([label, rate]) => <tr key={label}><th>{label}</th><td>{usd(rate, 1e6)}</td><td>{usd(rate, 1000)}</td><td>{usd(rate)}</td></tr>)}</tbody>
    </table></div>
    <p><small>Grading cost = (input tokens × input rate + output tokens × output rate) ÷ 1,000,000. Estimates assume uncached input, {settings.prompt_tokens_per_call.toLocaleString()} prompt tokens plus transcript tokens, and {settings.output_tokens_per_call.toLocaleString()} output tokens per call. Cached input may cost less; reasoning, retries and additional passes may cost more.</small></p>
    <label>Available account balance (USD, entered manually)<br /><input type="number" min="0" max="1000000000" step="0.01" placeholder="Enter balance from billing" value={balance} onChange={event => setBalance(event.target.value)} /></label>
    <p><small>This app does not read your live billing balance. Enter the current amount available for this model's provider. This value does not update billing. Recorded daily spending is not subtracted again. Other account activity can reduce capacity.</small></p>
    {balance !== "" && !valid && <p role="alert">Enter a USD balance between 0 and 1,000,000,000.</p>}
    {valid && !result && !error && <p role="status">Calculating capacity…</p>}
    {result && <><p>Estimated capacity for <strong>${Number(result.balance).toFixed(2)}</strong>, if spent entirely on one category:</p>
      <div className="budget-table"><table><thead><tr><th>Call category</th><th>Calls in estimate</th><th>Grading / call</th><th>Transcription + grading / call</th><th>Grading calls affordable</th><th>Full processing calls affordable</th></tr></thead>
        <tbody>{result.categories.map(row => <tr key={row.category}><th>{labels[row.category]}</th><td>{row.sample_calls.toLocaleString()}</td><td>{usd(row.grading_cost_per_call)}</td><td>{usd(row.total_cost_per_call)}</td><td>{capacity(row.grading_calls_affordable, row.grading_zero_api_cost)}</td><td>{capacity(row.total_calls_affordable, row.total_zero_api_cost)}</td></tr>)}</tbody>
      </table></div>
      <h4>Measured grading history · current provider and model</h4>
      {result.measured_grading.calls > 0 ? <>
        <p>{result.measured_grading.calls.toLocaleString()} distinct calls · {result.measured_grading.requests.toLocaleString()} requests · {usd(result.measured_grading.cost)} recorded charges.</p>
        <p>Measured tokens: {result.measured_grading.uncached_input_tokens.toLocaleString()} uncached input + {result.measured_grading.cached_input_tokens.toLocaleString()} cached input + {result.measured_grading.output_tokens.toLocaleString()} output.</p>
        <p>Historical average: <strong>{usd(result.measured_grading.cost_per_call)} / call</strong>. Estimated grading capacity at this average: <strong>{capacity(result.measured_grading.calls_affordable, result.measured_grading.zero_api_cost)}</strong> calls.</p>
      </> : <p>No measured grading usage is recorded for this provider and model. Actual cost is unknown.</p>}
      <p><small>History uses recorded provider token usage and the rates saved with each request, including repeat grading requests for the same call. It covers all recorded dates and call lengths for this provider/model; it is not specific to the three categories. Missing usage records and external spending are excluded. Historical averages may differ from future calls.</small></p>
      <p><small>Per-call costs are category totals divided by calls in that category. Capacity uses unrounded costs and rounds down to whole calls; it is not capped to inventory. Empty categories and unknown prices show Unavailable. These are estimates, not guaranteed counts. Exact charges require measured provider usage. Local API charges exclude compute costs.</small></p>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}


