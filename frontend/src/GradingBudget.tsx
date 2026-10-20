import { useEffect, useState } from "react";
import { api } from "./api";
import { dollars as usd } from "./money";
type Projection = {
  category: string; sample_calls: number; estimate_basis?: string; example_minutes?: number | null; transcription_cost_per_call?: string | null;
  grading_cost_per_call: string | null; total_cost_per_call: string | null;
  grading_calls_affordable: number | null; total_calls_affordable: number | null;
  grading_zero_api_cost: boolean; total_zero_api_cost: boolean;
};
type Measured = { calls: number; requests: number; cost: string | null; cost_per_call: string | null; calls_affordable: number | null; zero_api_cost: boolean; uncached_input_tokens: number; cached_input_tokens: number; output_tokens: number };
type Budget = { balance: string; categories: Projection[]; measured_grading: Measured };
type Settings = { cached_input_rate?: string | null; input_rate: string | null; output_rate: string | null; prompt_tokens_per_call: number; output_tokens_per_call: number };
const capacity = (count: number | null, free: boolean) => free ? "No API cost limit" : count === null ? "Unavailable" : count.toLocaleString();
const labels: Record<string, string> = { short: "Short · 5–10 min", medium: "Medium · 15–under 30 min", long: "Long · 30–60 min" };
export default function GradingBudget({ settings, model, refreshKey, transcription }: { settings: Settings; model: string; refreshKey: unknown; transcription?: { model: string; rate: string } }) {
  const [balance, setBalance] = useState("");
  const [result, setResult] = useState<Budget | null>(null);
  const [error, setError] = useState("");
  const valid = balance.trim() !== "" && Number.isFinite(Number(balance)) && Number(balance) >= 0 && Number(balance) <= 1e9;
  useEffect(() => {
    setResult(null); setError("");
    if (!valid && balance !== "") return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      api<Budget>(`/api/v1/development/budget?${new URLSearchParams({ balance: balance || "0" })}`, { signal: controller.signal })
        .then(value => { if (!controller.signal.aborted) setResult(value); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Budget unavailable"); });
    }, 400);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [balance, valid, refreshKey]);
  return <section aria-label="Grading cost and balance calculator" className="grading-budget">
    <h3>Call costs and balance</h3>
    {transcription && <p><small>Transcription: {transcription.model} · {usd(transcription.rate)}/min API charge. Grading: {model}.</small></p>}
    <label>Account balance · USD<br /><input type="number" min="0" max="1000000000" step="0.01" placeholder="e.g. 25.00" value={balance} onChange={event => setBalance(event.target.value)} /></label>
    <p><small>Enter your current billing balance. Costs below include transcription and grading.</small></p>
    {balance !== "" && !valid && <p role="alert">Enter a USD balance between 0 and 1,000,000,000.</p>}
    {(valid || balance === "") && !result && !error && <p role="status">Calculating capacity…</p>}
    {result && <>
      <div className="budget-table"><table>
        <thead><tr><th>Call length</th><th>Est. cost / call</th><th>Calls your balance covers</th></tr></thead>
        <tbody>{result.categories.map(row => <tr key={row.category}><th>{labels[row.category]}{row.estimate_basis === "duration_example" && <small className="cost-basis">{`${row.example_minutes}-min example`}</small>}</th><td>{usd(row.total_cost_per_call)}</td><td><strong>{balance === "" ? "Enter balance" : capacity(row.total_calls_affordable, row.total_zero_api_cost)}</strong></td></tr>)}</tbody>
      </table></div>
      <p><small>One transcription and one grade per call. Each row uses the full balance. Actual charges may vary.</small></p>
    </>}
    {error && <p role="alert">{error}</p>}
    <details className="cost-details">
      <summary>Token pricing and cost details</summary>
      <p>Model: <strong>{model}</strong>. USD rates:</p>
      <div className="budget-table"><table>
        <thead><tr><th>Token type</th><th>Per token</th><th>Per 1,000 tokens</th><th>Per 1 million tokens</th></tr></thead>
        <tbody>{[["Input · uncached", settings.input_rate], ["Input · cached", settings.cached_input_rate ?? null], ["Output · including reasoning", settings.output_rate]].map(([label, rate]) => <tr key={label}><th>{label}</th><td>{usd(rate, 1e6)}</td><td>{usd(rate, 1000)}</td><td>{usd(rate)}</td></tr>)}</tbody>
      </table></div>
      <p><small>Estimates use {settings.prompt_tokens_per_call.toLocaleString()} prompt tokens plus transcript tokens, and {settings.output_tokens_per_call.toLocaleString()} output tokens per call. Cost = (input tokens × input rate + output tokens × output rate) ÷ 1,000,000. Cached input may cost less; reasoning and repeat grades may cost more.</small></p>
      {result && <>
        <h4>Cost breakdown</h4>
        <div className="budget-table"><table><thead><tr><th>Call length</th><th>Transcription / call</th><th>Grading / call</th><th>Total / call</th></tr></thead>
          <tbody>{result.categories.map(row => <tr key={row.category}><th>{labels[row.category]}</th><td>{usd(row.transcription_cost_per_call)}</td><td>{usd(row.grading_cost_per_call)}</td><td>{usd(row.total_cost_per_call)}</td></tr>)}</tbody>
        </table></div>
        <h4>Recorded grading history</h4>
        {result.measured_grading.calls > 0 ? <>
          <p>{result.measured_grading.calls.toLocaleString()} distinct calls · {result.measured_grading.requests.toLocaleString()} requests · {usd(result.measured_grading.cost)} recorded charges.</p>
          <p>Tokens: {result.measured_grading.uncached_input_tokens.toLocaleString()} uncached input + {result.measured_grading.cached_input_tokens.toLocaleString()} cached input + {result.measured_grading.output_tokens.toLocaleString()} output.</p>
          <p>Historical average: {usd(result.measured_grading.cost_per_call)} / call. Balance covers approximately {capacity(result.measured_grading.calls_affordable, result.measured_grading.zero_api_cost)} calls at this average.</p>
        </> : <p>No measured grading usage is recorded for this provider and model. Actual cost is unknown.</p>}
        <p><small>History includes saved requests and repeat grades for this provider/model across all dates and call lengths. Missing records and external spending are excluded.</small></p>
      </>}
      <p><small>Balance is entered manually and is not synced with billing. Daily spending is not deducted again. Capacity uses unrounded category costs and rounds down to whole calls. Category averages use available transcript lengths and recording durations. With no calls in a category, the labeled example uses duration × transcript tokens/minute. Unknown prices stay unavailable. Local API charges exclude compute costs.</small></p>
    </details>
  </section>;
}
