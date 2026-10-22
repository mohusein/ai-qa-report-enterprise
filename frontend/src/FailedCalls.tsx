import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import "./failedCalls.css";

type FailedCall = { evaluation_id: number; qa_score?: number | null; agent_name?: string; call_date?: string; processing_error?: string; regrade_error?: string; retry_status?: string; retry_error?: string };
type Listing = { items: FailedCall[]; total: number; writes_enabled: boolean; reason?: string };
type Attempt = { evaluationId: number; jobId: number; status: string; error?: string; final_result?: string; non_gradable_reason_detail?: string };
const active = (status: string) => ["queued", "processing"].includes(status);

// Display hints only: raw errors and server regrade decisions remain authoritative.
export function failureSummary(message = "") {
  if (/speaker_role|speaker.role|diarization/i.test(message)) return { category: "Speaker validation", title: "Speaker roles need validation", help: "Inspect the speaker evidence before considering another grading attempt." };
  if (/insufficient_quota|credit_balance_exhausted|no credits|quota exceeded/i.test(message)) return { category: "Provider credits", title: "Provider credits or quota unavailable", help: "Check the provider allowance before retrying this call." };
  if (/RateLimitError|rate.limit|\b429\b/i.test(message)) return { category: "Provider limit", title: "Provider request limit reported", help: "Check the provider limit and technical details before retrying." };
  if (/transcri|whisper|audio/i.test(message)) return { category: "Transcription", title: "Audio transcription did not complete", help: "Check audio availability and transcription service health." };
  return { category: "Processing", title: "Call processing needs attention", help: "Open the evaluation and inspect the error details to identify the next step." };
}
function callDate(value?: string) {
  if (!value || Number.isNaN(Date.parse(value))) return "Date unavailable";
  return new Date(value).toLocaleString();
}

export default function FailedCalls({ onOpen, refreshKey = 0 }: { onOpen: (id: number) => void; refreshKey?: number }) {
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState<number | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [retryStatus, setRetryStatus] = useState("");
  const [actionError, setActionError] = useState<{ id: number; message: string } | null>(null);
  const pending = useRef(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setData(null);
    api<Listing>(`/api/v1/failed-calls?limit=25&offset=${offset}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setData(value); })
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message || "Failed calls could not be loaded."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [offset, refresh, refreshKey]);
  useEffect(() => {
    if (!attempt || !active(attempt.status)) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      api<{ status: string; error?: string; final_result?: string; non_gradable_reason_detail?: string }>(`/api/v1/failed-calls/${attempt.evaluationId}/regrade/${attempt.jobId}`, { signal: controller.signal })
        .then(value => {
          if (controller.signal.aborted) return;
          setAttempt({ ...attempt, ...value }); setError("");
          if (!active(value.status)) setRefresh(value => value + 1);
        })
        .catch(reason => { if (!controller.signal.aborted) setError(`Regrade status unavailable: ${reason.message}. Use Refresh to check again.`); });
    }, 3000);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [attempt, refresh]);
  async function regrade(evaluationId: number, ringingOnly = false) {
    if (pending.current || !data?.writes_enabled || (attempt && active(attempt.status))) return;
    pending.current = true; setBusy(evaluationId); setError(""); setActionError(null);
    try {
      const result = await api<{ job_id: number; status: string }>(`/api/v1/failed-calls/${evaluationId}/regrade${ringingOnly ? "?ringing_only_confirmed=true" : ""}`, { method: "POST" });
      if (alive.current) setAttempt({ evaluationId, jobId: result.job_id, status: result.status });
    } catch (reason) { if (alive.current) setActionError({ id: evaluationId, message: reason instanceof Error ? reason.message : "Regrade could not be queued." }); }
    finally { pending.current = false; if (alive.current) setBusy(null); }
  }
  const hasFilters = !!(search.trim() || category || retryStatus);
  const visibleCalls = (data?.items || []).filter(call => {
    const message = call.retry_error || call.processing_error || call.regrade_error || "Grading failed.";
    const matchesSearch = [call.evaluation_id, call.agent_name, call.processing_error, call.regrade_error, call.retry_error].join(" ").toLowerCase().includes(search.trim().toLowerCase());
    return matchesSearch && (!category || failureSummary(message).category === category) && (!retryStatus || (call.retry_status || "none") === retryStatus);
  });
  const retryOptions = Array.from(new Set(["none", ...(data?.items || []).map(call => call.retry_status || "none"), ...(retryStatus ? [retryStatus] : [])]));
  function clearFilters() { setSearch(""); setCategory(""); setRetryStatus(""); }
  return <section className="subpage failed-calls">
    <header className="failure-heading">
      <div><span className="failure-kicker">PROCESSING RECOVERY</span><h2>Failed Calls</h2>
        <p>Find interrupted calls, understand the reported problem, and inspect the evaluation.</p></div>
      <button type="button" onClick={() => setRefresh(value => value + 1)} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button>
    </header>
    <div className="failure-explainer"><strong>Processing errors, separate from QA grades</strong><p>A QA FAIL result is not a processing failure. Regrading uses API credits and preserves grade history. This queue is independent of the dashboard filters.</p></div>
    {loading && <p role="status">Loading failed calls…</p>}
    {error && <p role="alert">{error}</p>}
    {data && !data.writes_enabled && <div className="failure-notice" role="status"><strong>Regrading unavailable</strong><p>{data.reason || "Regrading is disabled on this service."} You can still open calls and inspect their details.</p></div>}
    {attempt && <p role={attempt.status === "failed" ? "alert" : "status"}>
      Call {attempt.evaluationId}: {attempt.status === "queued" ? "Regrade queued. Waiting for the worker." : attempt.status === "processing" ? "Regrading in progress; recovering transcription if needed…" : attempt.status === "completed" && attempt.final_result === "NON_GRADABLE" ? `Not gradable. ${attempt.non_gradable_reason_detail || "No usable conversation was available; no AI grade was assigned."}` : attempt.status === "completed" ? `Regrade completed. Result: ${attempt.final_result || "available in the evaluation"}.` : attempt.status === "review_required" ? "Regrade completed; human review is required." : attempt.status === "failed" ? `Regrade failed: ${attempt.error || "Open the call for details."}` : `Regrade ${attempt.status}.`}
    </p>}
    {data && <>
      <div className="failure-summary" aria-label="Failed call summary">
        <div><span>Total in queue</span><strong>{data.total.toLocaleString()}</strong><small>Calls with processing errors</small></div>
        <div><span>On this page</span><strong>{data.items.length.toLocaleString()}</strong><small>Up to 25 calls per page</small></div>
        <div><span>Regrading</span><strong className="failure-availability">{data.writes_enabled ? "Available" : "Unavailable"}</strong><small>{data.writes_enabled ? "One call at a time" : "Inspection remains available"}</small></div>
      </div>
      <section className="failure-filters" aria-labelledby="failure-filters-title">
        <div className="failure-filter-heading"><div><h3 id="failure-filters-title">Find calls on this page</h3><p>Search and filters apply to the {data.items.length} loaded calls. Use Previous or Next to inspect other pages.</p></div><button type="button" onClick={clearFilters} disabled={!hasFilters}>Clear filters</button></div>
        <div className="failure-filter-fields">
          <label htmlFor="failure-search">Call ID, agent, or error<input id="failure-search" type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search this page" /></label>
          <label htmlFor="failure-category">Reported problem<select id="failure-category" value={category} onChange={event => setCategory(event.target.value)}><option value="">All problems</option>{["Transcription", "Provider credits", "Provider limit", "Speaker validation", "Processing"].map(value => <option key={value} value={value}>{value}</option>)}</select></label>
          <label htmlFor="failure-retry">Last regrade<select id="failure-retry" value={retryStatus} onChange={event => setRetryStatus(event.target.value)}><option value="">All retry states</option>{retryOptions.map(value => <option key={value} value={value}>{value === "none" ? "No attempt recorded" : value.replaceAll("_", " ")}</option>)}</select></label>
        </div>
        <p className="failure-filter-result" role="status">Showing {visibleCalls.length} of {data.items.length} calls on this page{hasFilters ? " · Filters applied" : ""}.</p>
      </section>
      <div className="failure-list-heading"><h3>Calls needing attention</h3><span>{data.total ? `${offset + 1}–${offset + data.items.length} of ${data.total.toLocaleString()}` : "0 calls"}</span></div>
      <div className="failure-list">
      {visibleCalls.map(call => {
        const message = call.retry_error || call.processing_error || call.regrade_error || "Grading failed.";
        const summary = failureSummary(message);
        return <article className="failure-card" key={call.evaluation_id}>
          <header><div><span className="failure-call-id">Call {call.evaluation_id}</span><h4>{call.agent_name || "Unknown agent"}</h4><span className="failure-date">{callDate(call.call_date)}</span></div><span className="failure-category">{summary.category}</span></header>
          <div className="failure-description"><h5>{summary.title}</h5><p>{summary.help}</p></div>
          <p>Current score: {call.qa_score == null ? "Not scored" : Number.isFinite(call.qa_score) && call.qa_score >= 0 && call.qa_score <= 100 ? `${call.qa_score}%` : "Invalid score"}. A manual score change does not repair failed AI processing.</p>
          <div className="failure-card-footer"><span>Last regrade: <strong>{call.retry_status ? call.retry_status.replaceAll("_", " ") : "No attempt recorded"}</strong></span>
            <div className="failure-actions"><button type="button" onClick={() => onOpen(call.evaluation_id)}>Open call</button>
              <button type="button" onClick={() => void regrade(call.evaluation_id)} disabled={!data.writes_enabled || busy !== null || !!(attempt && active(attempt.status)) || call.retry_status === "processing"}>
                {busy === call.evaluation_id ? "Queueing regrade…" : "Regrade call"}
              </button></div>
          </div>
          {[call.retry_error, call.regrade_error, call.processing_error].some(value => value?.startsWith("EmptyTranscriptionError:")) && <>
            <p>If you listened and heard only ringing, confirm below. This saves “Not gradable” with no score and preserves the previous grade.</p>
            <button type="button" onClick={() => void regrade(call.evaluation_id, true)} disabled={!data.writes_enabled || busy !== null || !!(attempt && active(attempt.status)) || call.retry_status === "processing"}>Mark ringing only</button>
          </>}
          {actionError?.id === call.evaluation_id && <p role="alert">{actionError.message}</p>}
          <details className="failure-details"><summary>Technical details for call {call.evaluation_id}</summary>
            {call.processing_error && <div><strong>Processing error</strong><pre>{call.processing_error}</pre></div>}
            {call.regrade_error && <div><strong>Regrade error</strong><pre>{call.regrade_error}</pre></div>}
            {call.retry_error && <div><strong>Latest retry error</strong><pre>{call.retry_error}</pre></div>}
            {!call.processing_error && !call.regrade_error && !call.retry_error && <p>No technical error was recorded.</p>}
          </details>
        </article>;
      })}
      </div>
      {!!data.items.length && !visibleCalls.length && <div className="failure-empty"><h3>No calls match these page filters</h3><p>Try another search or clear filters to see the loaded calls.</p><button type="button" onClick={clearFilters}>Show all calls on this page</button></div>}
      {!data.items.length && <div className="failure-empty"><h3>No failed calls on this page.</h3><p>{data.total ? "Use Previous to return to the queue." : "There are no processing failures in the queue."}</p></div>}
      <nav className="table-pagination" aria-label="Failed call pages"><button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - 25))}>Previous</button><span>Page {Math.floor(offset / 25) + 1}</span><button disabled={offset + 25 >= data.total} onClick={() => setOffset(value => value + 25)}>Next</button></nav>
    </>}
  </section>;
}
