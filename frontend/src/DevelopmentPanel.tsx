import { useEffect, useRef, useState } from "react";
import { api } from "./api";

type Category = "short" | "medium" | "long" | "continuous";
type Options = {
  dialers: Array<{ value: string; label: string }>;
  transcription_model: string;
  grading_model: string;
  transcription_rate_per_minute: string;
  continuous_token_estimate: number;
  estimate_note: string;
};
type Candidate = {
  ingestion_id: number;
  filename: string;
  duration_seconds: number;
  estimated_cost: string;
  estimated_grading_tokens: number;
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

  const locked = busy || running || candidate !== null;
  return (
    <section className="panel" style={{ padding: "1.25rem", margin: "1rem 0", border: "1px solid #607080", borderRadius: 12 }}>
      <h2>Development mode</h2>
      <p>Choose calls by length. Review an estimated API cost before any recording is downloaded.</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "end" }}>
        <label>Dialer<br />
          <select value={dialer} disabled={locked || !options} onChange={(event) => setDialer(event.target.value)}>
            {options?.dialers.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </label>
        <label>Call category<br />
          <select value={category} disabled={locked} onChange={(event) => setCategory(event.target.value as Category)}>
            <option value="short">Short: 5–10 minutes · 10 estimated grading tokens</option>
            <option value="medium">Medium: 15–under 30 minutes · 100 estimated grading tokens</option>
            <option value="long">Long: 30–60 minutes · 1,000 estimated grading tokens</option>
            <option value="continuous">Continuous: any length · no total call limit</option>
          </select>
        </label>
        <button disabled={!options || !dialer || locked} onClick={() => void start()}>
          {category === "continuous" ? "Start continuous" : "Find eligible call"}
        </button>
        <button disabled={!running && !candidate && !busy} onClick={stop}>Stop</button>
      </div>
      {options && <p><small>Transcription: {options.transcription_model} · estimated ${options.transcription_rate_per_minute}/minute. Grading: {options.grading_model}, local API charge $0. {options.estimate_note}</small></p>}
      {candidate && <div role="group" aria-label="Approve recording" style={{ marginTop: 16, padding: 16, border: "1px solid #607080", borderRadius: 8 }}>
        <strong>{candidate.filename}</strong>
        <p>Duration: {(candidate.duration_seconds / 60).toFixed(2)} minutes</p>
        <p>Estimated API cost: <strong>${Number(candidate.estimated_cost).toFixed(6)}</strong> USD</p>
        <p>Estimated grading tokens: {candidate.estimated_grading_tokens}. This estimate is not a measured token count.</p>
        <p>Download and prepare this call for grading?</p>
        <button disabled={busy} onClick={() => void decide(true)}>Yes — pull and queue</button>{" "}
        <button disabled={busy} onClick={() => void decide(false)}>No — skip this call</button>
      </div>}
      {costs && <p>Recorded API cost for {costs.reporting_date}: <strong>${Number(costs.recorded_daily_cost).toFixed(6)}</strong>. {costs.usage_records === 0 ? "No usage records are available yet; this is not confirmation of zero spending." : costs.note}</p>}
      {busy && <p role="status">Working…</p>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert" style={{ color: "#d84a4a" }}>{error}</p>}
    </section>
  );
}
