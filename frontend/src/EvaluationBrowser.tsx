import type { ReactNode } from "react";
import type { Call } from "./types";
import "./evaluationBrowser.css";

type Props = { items: Call[]; state: "idle" | "loading" | "ready" | "error"; onOpen: (id: number) => void; onRefresh: () => void; badge: (value: string) => ReactNode };
function callTime(value: string | undefined) {
  if (!value) return "Unavailable";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return new Date(`${value}T00:00:00`).toLocaleDateString();
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}
export default function EvaluationBrowser({ items, state, onOpen, onRefresh, badge }: Props) {
  const ready = state === "ready";
  return <section className="evaluation-browser" aria-labelledby="evaluation-results-title" aria-busy={state === "loading"}>
    <header className="evaluation-results-heading"><div><h3 id="evaluation-results-title">Call results</h3><p role="status">{ready ? `${items.length.toLocaleString()} ${items.length === 1 ? "call" : "calls"} loaded${items.length >= 100 ? " · First 100 matches; narrow the filters to see specific calls." : " · Matching your current filters"}` : state === "error" ? "Call results could not be loaded." : "Loading matching calls…"}</p></div><button type="button" className="evaluation-refresh" onClick={onRefresh} disabled={state === "loading"}>Refresh results</button></header>
    {state === "error" && <div className="evaluation-message" role="alert">Try refreshing results. Your filters are preserved.</div>}
    {ready && !items.length && <div className="evaluation-message"><h4>No calls match these filters</h4><p>Try a wider date range or remove a selection above.</p></div>}
    {ready && <div className="evaluation-cards">{items.map(call => {
      const reason = call.non_gradable_reason_detail || call.review_reason || call.processing_error || call.non_gradable_reason || (call.overall_status ? `${call.overall_status.replaceAll("_", " ").toLowerCase()} evaluation with auditable transcript evidence.` : "Evaluation is processing or unavailable; no grade has been saved yet.");
      const agent = call.agent_name || (call.agent_correlation_status === "PENDING" ? "Agent pending correlation" : "Unknown agent");
      const status = call.final_result || call.overall_status || "PROCESSING";
      const duration = call.duration_seconds ?? call.audio_duration_seconds;
      const metadata = [["Client", call.client || "Unmapped"], ["Campaign", call.campaign_id || "Unknown campaign"], ["Dialer", call.vicidial_system || call.source_dialer || "Unknown dialer"], ["Team", call.user_group || "Unassigned team"], ["Call date", callTime(call.call_date || call.call_timestamp)], ["Duration", duration == null ? "Unavailable" : `${Math.floor(duration / 60)}m ${Math.round(duration % 60)}s`], ["Disposition", call.raw_disposition || call.disposition || "Unavailable"], ["Calibration", call.calibration_program || call.selected_calibration || "Unavailable"]];
      return <article className="evaluation-card" key={call.evaluation_id} aria-label={`Evaluation ${call.evaluation_id}`}>
        <header><div><p className="evaluation-lead">{call.lead_id ? `Lead ${call.lead_id}` : `Evaluation ${call.evaluation_id}`}</p><h4>{agent}</h4></div><div className="evaluation-grade"><span>Grade / Status</span>{badge(status)}</div></header>
        <dl>{metadata.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <div className="evaluation-findings"><h5>Findings</h5>{reason.length > 200 ? <details><summary><span>{reason.slice(0, 200).trimEnd()}…</span><b>Read full findings</b></summary><p>{reason}</p></details> : <p>{reason}</p>}</div>
        <footer><span>Evaluation #{call.evaluation_id}</span><button type="button" onClick={() => onOpen(call.evaluation_id)} aria-label={`Open evaluation ${call.evaluation_id}${call.lead_id ? ` for lead ${call.lead_id}` : ""}`}>Open evaluation <span aria-hidden="true">→</span></button></footer>
      </article>;
    })}</div>}
  </section>;
}
