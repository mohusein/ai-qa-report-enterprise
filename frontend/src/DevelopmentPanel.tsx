import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import GradingBudget from "./GradingBudget";
import { dollars } from "./money";

type Category = "short" | "medium" | "long" | "continuous";
type CostEstimate = {
  estimated_input_tokens: number;
  estimated_output_tokens: number;
  estimated_transcription_cost: string;
  estimated_grading_cost: string | null;
  estimated_total_cost: string | null;
};
const categoryLabels: Record<string, string> = { short: "Short · 5–10 min", medium: "Medium · 15–under 30 min", long: "Long · 30–60 min" };
type Options = {
  dialers: Array<{ value: string; label: string }>;
  transcription_model: string;
  grading_model: string;
  grading_provider: string;
  transcription_rate_per_minute: string;
  continuous_token_estimate: number;
  estimate_note: string;
  grading_estimate_settings: {
    input_rate: string | null;
    cached_input_rate: string | null;
    output_rate: string | null;
    prompt_tokens_per_call: number;
    output_tokens_per_call: number;
    pricing_url: string | null;
  };
  transcription_estimate: {
    recordings: number;
    estimated_recordings: number;
    missing_estimates: number;
    estimated_tokens: number;
    pending_recordings: number;
    pending_estimated_tokens: number;
    pending_missing_estimates: number;
    tokens_per_minute: number;
    uncategorized_recordings: number;
    categories: Array<CostEstimate & { category: string; recordings: number; estimated_tokens: number }>;
  };
  transcription_estimate_note: string;
};
type Candidate = CostEstimate & {
  ingestion_id: number;
  filename: string;
  duration_seconds: number;
  estimated_cost: string;
  estimated_grading_tokens: number;
  estimated_transcript_tokens: number;
  quote: string;
};
type Preview = { candidate: Candidate | null; missing_duration: number; message: string };
type Costs = { recorded_daily_cost: string; usage_records: number; reporting_date: string; note: string };

export default function DevelopmentPanel() {
  const [options, setOptions] = useState<Options | null>(null);
  const [dialer, setDialer] = useState("");
  const [category, setCategory] = useState<Category>("short");
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [costs, setCosts] = useState<Costs | null>(null);
  const [running, setRunning] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [needsLogin, setNeedsLogin] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [refreshingEstimate, setRefreshingEstimate] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const generation = useRef(0);
  const busyRef = useRef(false);

  useEffect(() => {
    let mounted = true;
    api<Options>("/api/v1/development/options").then((value) => {
      if (mounted) {
        setOptions(value);
        setDialer(value.dialers[0]?.value || "");
      }
    }).catch((reason) => {
      if (mounted && reason instanceof ApiError && (reason.status === 401 || reason.status === 403)) setNeedsLogin(true);
      if (mounted) setError(reason instanceof Error ? reason.message : "Development configuration unavailable");
    });
    return () => { mounted = false; generation.current += 1; };
  }, []);

  useEffect(() => {
    let mounted = true;
    const refresh = () => api<Costs>("/api/v1/development/costs").then((value) => {
      if (mounted) setCosts(value);
    }).catch(() => {});
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { mounted = false; window.clearInterval(timer); };
  }, []);

  async function findCall() {
    if (!dialer || busyRef.current) return;
    const current = generation.current;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ dialer, category });
      const result = await api<Preview>(`/api/v1/development/preview?${query}`);
      if (generation.current === current) {
        setCandidate(result.candidate);
        setMessage(result.candidate ? "Review the estimate, then choose Yes or No." : `${result.message} ${result.missing_duration} recordings lack usable duration metadata.`);
      }
    } catch (reason) {
      if (generation.current === current) {
        setError(reason instanceof Error ? reason.message : "Unable to preview a call");
        setRunning(false);
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!running || candidate || busy) return;
    const timer = window.setTimeout(() => { void findCall(); }, 2000);
    return () => window.clearTimeout(timer);
  }, [running, candidate, busy, dialer, category]);

  async function start() {
    generation.current += 1;
    setCandidate(null);
    setRunning(category === "continuous");
    await findCall();
  }

  function stop() {
    generation.current += 1;
    setRunning(false);
    setCandidate(null);
    setMessage("Stopped selecting calls. An approved download already in progress may finish.");
  }

  async function decide(approved: boolean) {
    if (!candidate || busyRef.current) return;
    const current = generation.current;
    const chosen = candidate;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ status: string; message: string }>("/api/v1/development/decision", {
        method: "POST",
        body: JSON.stringify({ quote: chosen.quote, approved }),
      });
      if (generation.current === current) {
        setCandidate(null);
        setMessage(result.message);
      }
    } catch (reason) {
      if (generation.current === current) {
        setError(reason instanceof Error ? reason.message : "Decision failed");
        setCandidate(null);
        setRunning(false);
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function logOut() {
    if (loggingOut || busy || refreshingEstimate) return;
    generation.current += 1;
    setRunning(false);
    setCandidate(null);
    setLoggingOut(true);
    setError("");
    try {
      await api("/api/v1/auth/logout", { method: "POST" });
      setOptions(null);
      setCosts(null);
      setPassword("");
      setUsername("");
      setNeedsLogin(true);
      window.location.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Log out failed. Please try again.");
      setLoggingOut(false);
    }
  }

  const locked = busy || running || candidate !== null || loggingOut;
  const estimate = options?.transcription_estimate;
  return (
    <section className="panel" style={{ padding: "1.25rem", margin: "1rem 0", border: "1px solid #607080", borderRadius: 12 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
        <h2>Development mode</h2>
        {options && !needsLogin && <button type="button" disabled={loggingOut || busy || refreshingEstimate} onClick={() => void logOut()}>
          {loggingOut ? "Logging out…" : "Log out"}
        </button>}
      </div>
      <p>Choose calls by length. Review an estimated API cost before any recording is downloaded.</p>
      {needsLogin && <form onSubmit={async (event) => {
        event.preventDefault();
        setBusy(true);
        setError("");
        try {
          await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
          window.location.reload();
        } catch (reason) {
          setError(reason instanceof Error ? reason.message : "Sign in failed");
        } finally { setBusy(false); }
      }}>
        <p>Sign in with your QA dashboard account to use development controls.</p>
        <label>Username <input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /></label>{" "}
        <label>Password <input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>{" "}
        <button disabled={busy} type="submit">Sign in</button>
      </form>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "end" }}>
        <label>Dialer<br />
          <select value={dialer} disabled={locked || !options} onChange={(event) => setDialer(event.target.value)}>
            {options?.dialers.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </label>
        <label>Call category<br />
          <select value={category} disabled={locked} onChange={(event) => setCategory(event.target.value as Category)}>
            <option value="short">Short: 5–10 minutes</option>
            <option value="medium">Medium: 15–under 30 minutes</option>
            <option value="long">Long: 30–60 minutes</option>
            <option value="continuous">Continuous: any length · no total call limit</option>
          </select>
        </label>
        <button disabled={!options || !dialer || locked} onClick={() => void start()}>
          {category === "continuous" ? "Start continuous" : "Find eligible call"}
        </button>
        <button disabled={!running && !candidate && !busy} onClick={stop}>Stop</button>
      </div>
      {options && <GradingBudget settings={options.grading_estimate_settings} model={`${options.grading_model} (${options.grading_provider})`} refreshKey={options} transcription={{ model: options.transcription_model, rate: options.transcription_rate_per_minute }} />}
      {estimate && <details aria-label="Estimated transcription tokens" style={{ marginTop: 16, padding: 16, border: "1px solid #607080", borderRadius: 8 }}>
        <summary>Recording inventory and estimates</summary>
        <p>Estimated tokens and USD cost for one transcription and grading pass over every recording in each category, including previously transcribed calls.</p>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", textAlign: "left" }}>
            <thead><tr><th>Call category</th><th>Calls</th><th>Transcript tokens</th><th>Grading input tokens</th><th>Grading output tokens</th><th>Transcription cost</th><th>Grading cost</th><th>Total cost</th></tr></thead>
            <tbody>{estimate.categories.map((item) => <tr key={item.category} style={{ fontWeight: item.category === category ? 700 : 400 }}>
              <td>{categoryLabels[item.category]}</td><td>{item.recordings.toLocaleString()}</td>
              <td>{item.estimated_tokens.toLocaleString()}</td><td>{item.estimated_input_tokens.toLocaleString()}</td><td>{item.estimated_output_tokens.toLocaleString()}</td>
              <td>{dollars(item.estimated_transcription_cost)}</td><td>{dollars(item.estimated_grading_cost)}</td><td>{dollars(item.estimated_total_cost)}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <p><small>{estimate.uncategorized_recordings.toLocaleString()} recordings are outside these duration ranges or lack duration data and are excluded from this table. Grading assumes one pass, {options.grading_estimate_settings.prompt_tokens_per_call.toLocaleString()} prompt tokens plus transcript tokens, and {options.grading_estimate_settings.output_tokens_per_call.toLocaleString()} output tokens per call. Retries and extra reasoning may increase actual charges.</small></p>
        <p><small>Grading rates per million tokens: input {dollars(options.grading_estimate_settings.input_rate)}, output {dollars(options.grading_estimate_settings.output_rate)}. {options.grading_estimate_settings.pricing_url && <a href={options.grading_estimate_settings.pricing_url} target="_blank" rel="noreferrer">Pricing source</a>}</small></p>
        <p>All recordings: <strong>{estimate.estimated_recordings > 0 || estimate.recordings === 0 ? estimate.estimated_tokens.toLocaleString() : "Unavailable"}</strong> estimated tokens across {estimate.estimated_recordings.toLocaleString()} of {estimate.recordings.toLocaleString()} recordings.</p>
        <p>Awaiting transcription: <strong>{estimate.pending_recordings > estimate.pending_missing_estimates || estimate.pending_recordings === 0 ? estimate.pending_estimated_tokens.toLocaleString() : "Unavailable"}</strong> estimated tokens for {estimate.pending_recordings.toLocaleString()} recordings.</p>
        {estimate.missing_estimates > 0 && <p>{estimate.missing_estimates.toLocaleString()} recordings lack usable duration or transcript data and are excluded, including {estimate.pending_missing_estimates.toLocaleString()} awaiting transcription.</p>}
        <p><small>{options.transcription_estimate_note} Duration estimate: {estimate.tokens_per_minute.toLocaleString()} tokens/minute.</small></p>
        <button disabled={refreshingEstimate || busy} onClick={async () => {
          setRefreshingEstimate(true);
          try { setOptions(await api<Options>("/api/v1/development/options")); }
          catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to refresh token estimates"); }
          finally { setRefreshingEstimate(false); }
        }}>{refreshingEstimate ? "Refreshing…" : "Refresh token estimates"}</button>
      </details>}
      {options && <details className="cost-details"><summary>Processing configuration</summary><p><small>Transcription: {options.transcription_model} · estimated {dollars(options.transcription_rate_per_minute)}/minute. Grading: {options.grading_model} ({options.grading_provider}). {options.estimate_note}</small></p></details>}
      {candidate && <div role="group" aria-label="Approve recording" style={{ marginTop: 16, padding: 16, border: "1px solid #607080", borderRadius: 8 }}>
        <strong>{candidate.filename}</strong>
        <p>Duration: {(candidate.duration_seconds / 60).toFixed(2)} minutes</p>
        <p>Estimated transcription API cost: <strong>{dollars(candidate.estimated_cost)}</strong> USD</p>
        <p>Estimated grading cost: <strong>{dollars(candidate.estimated_grading_cost)}</strong> · Estimated total: <strong>{dollars(candidate.estimated_total_cost)}</strong> USD</p>
        <p>Estimated grading tokens: {candidate.estimated_input_tokens.toLocaleString()} input + {candidate.estimated_output_tokens.toLocaleString()} output.</p>
        <p>Estimated transcript text tokens: {candidate.estimated_transcript_tokens.toLocaleString()}. This is an estimate, not measured usage.</p>
        <p>Download and prepare this call for grading?</p>
        <button disabled={busy} onClick={() => void decide(true)}>Yes — pull and queue</button>{" "}
        <button disabled={busy} onClick={() => void decide(false)}>No — skip this call</button>
      </div>}
      {costs && <p>Recorded API cost for {costs.reporting_date}: <strong>{dollars(costs.recorded_daily_cost)}</strong>. {costs.usage_records === 0 ? "No usage records are available yet; this is not confirmation of zero spending." : costs.note}</p>}
      {busy && <p role="status">Working…</p>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert" style={{ color: "#d84a4a" }}>{error}</p>}
    </section>
  );
}
