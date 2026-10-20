import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import "./failedCalls.css";

type FailedCall = { evaluation_id: number; qa_score?: number | null; agent_name?: string; call_date?: string; processing_error?: string; regrade_error?: string; retry_status?: string; retry_error?: string };
type Listing = { items: FailedCall[]; total: number; writes_enabled: boolean; reason?: string };
type Attempt = { evaluationId: number; jobId: number; status: string; error?: string; final_result?: string; non_gradable_reason_detail?: string };
const active = (status: string) => ["queued", "processing"].includes(status);

export default function FailedCalls({ onOpen, refreshKey = 0 }: { onOpen: (id: number) => void; refreshKey?: number }) {
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState<number | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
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
  return <section className="subpage failed-calls">
    <h2>Failed Calls</h2>
    <p>Calls with processing or grading errors. A QA FAIL result is not a processing failure. Regrading uses API credits and preserves grade history.</p>
    <button type="button" onClick={() => setRefresh(value => value + 1)} disabled={loading}>Refresh</button>
    {loading && <p role="status">Loading failed calls…</p>}
    {error && <p role="alert">{error}</p>}
    {data && !data.writes_enabled && <p role="status">{data.reason}</p>}
    {attempt && <p role={attempt.status === "failed" ? "alert" : "status"}>
      Call {attempt.evaluationId}: {attempt.status === "queued" ? "Regrade queued. Waiting for the worker." : attempt.status === "processing" ? "Regrading in progress; recovering transcription if needed…" : attempt.status === "completed" && attempt.final_result === "NON_GRADABLE" ? `Not gradable. ${attempt.non_gradable_reason_detail || "No usable conversation was available; no AI grade was assigned."}` : attempt.status === "completed" ? `Regrade completed. Result: ${attempt.final_result || "available in the evaluation"}.` : attempt.status === "review_required" ? "Regrade completed; human review is required." : attempt.status === "failed" ? `Regrade failed: ${attempt.error || "Open the call for details."}` : `Regrade ${attempt.status}.`}
    </p>}
    {data && <><p>{data.total.toLocaleString()} failed calls</p>
      {data.items.map(call => <section className="panel" key={call.evaluation_id}>
        <h3>Call {call.evaluation_id} · {call.agent_name || "Unknown agent"}</h3>
        <p>{call.retry_error || call.processing_error || call.regrade_error || "Grading failed."}</p>
        <p>Current score: {call.qa_score == null ? "Not scored" : Number.isFinite(call.qa_score) && call.qa_score >= 0 && call.qa_score <= 100 ? `${call.qa_score}%` : "Invalid score"}. A manual score change does not repair failed AI processing.</p>
        {call.retry_status && <p>Last regrade: {call.retry_status.replaceAll("_", " ")}</p>}
        <button type="button" onClick={() => onOpen(call.evaluation_id)}>Open call</button>{" "}
        <button type="button" onClick={() => void regrade(call.evaluation_id)} disabled={!data.writes_enabled || busy !== null || !!(attempt && active(attempt.status)) || call.retry_status === "processing"}>
          {busy === call.evaluation_id ? "Queueing regrade…" : "Regrade call"}
        </button>
        {[call.retry_error, call.regrade_error, call.processing_error].some(value => value?.startsWith("EmptyTranscriptionError:")) && <>
          <p>If you listened and heard only ringing, confirm below. This saves “Not gradable” with no score and preserves the previous grade.</p>
          <button type="button" onClick={() => void regrade(call.evaluation_id, true)} disabled={!data.writes_enabled || busy !== null || !!(attempt && active(attempt.status)) || call.retry_status === "processing"}>Mark ringing only</button>
        </>}
        {actionError?.id === call.evaluation_id && <p role="alert">{actionError.message}</p>}
      </section>)}
      {!data.items.length && <p>No failed calls on this page.</p>}
      <div className="table-pagination"><button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - 25))}>Previous</button><button disabled={offset + 25 >= data.total} onClick={() => setOffset(value => value + 25)}>Next</button></div>
    </>}
  </section>;
}
