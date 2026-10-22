import { criterionStatus } from "./CriterionPoints";
import { useEffect, useRef, useState } from "react";
import { api, audioUrl, transcriptUrl } from "./api";
import type { Call, Evaluation } from "./types";
import TransferQaReport from "./TransferQaReport";
import RegradeHint from "./RegradeHint";
import "./TransferQa.css";

const counterHelp: Record<string, string> = {
  pass_count: "Finalized PASS decisions in the transfer report. The percentage uses PASS plus FAIL decisions as its denominator. Calls awaiting evidence or review are excluded.",
  fail_count: "Finalized FAIL decisions in the transfer report. The percentage uses FAIL divided by PASS plus FAIL. These are transfer outcomes, not general QA grades.",
  total_candidates: "All calls with an XFER disposition, including those still awaiting confirmation or a final decision.",
  confirmed_xfer: "Transfer records linked to a confirmed call identity. Confirmation alone does not mean the call passed QA.",
};
const fieldHelp: Record<string, string> = {
  lead_id: "Enter a complete numeric lead ID. This is an exact match; leave blank to search by another field.",
  agent: "Search by all or part of an agent name or username. Matching ignores capitalization.",
  campaign: "Search by all or part of the campaign name or ID. Multiple populated fields narrow the results together.",
};
const cardViews: Record<string, string> = { pass_count: "pass", fail_count: "fail", total_candidates: "transfers", confirmed_xfer: "call_bound" };
const viewNames: Record<string, string> = { pass: "Passed calls", fail: "Failed calls", transfers: "All transfers", call_bound: "Call-bound transfers" };
const emptySearch = { lead_id: "", agent: "", campaign: "" };
type AudioSegment = { ingestion_id: number; start: number; end: number; recording_start_seconds: number; text: string; speaker?: string; speaker_label?: string; speaker_id?: string; speaker_role?: string };
function audioTimestamp(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60].map(value => String(value).padStart(2, "0")).join(":");
}
type Analysis = { summary?: string; overall_status?: string; score?: number | null;
  review_reason?: string; rubric_version?: string; program?: string;
  criteria?: Array<{ key?: string; criterion_id?: string; name?: string; description?: string;
    status?: string; rationale?: string; reason?: string; evidence?: unknown }> };

export default function TransferQa({ canReview = false, onOpenEvaluation, showReport = true }: {
  canReview?: boolean; onOpenEvaluation?: (id: number) => void; showReport?: boolean;
}) {
  const [view, setView] = useState("transfers");
  const [counters, setCounters] = useState<Record<string, number> | null>(null);
  const [counterError, setCounterError] = useState("");
  const [query, setQuery] = useState(emptySearch);
  const [search, setSearch] = useState(emptySearch);
  const [submitted, setSubmitted] = useState(false);
  const fieldErrors: Partial<Record<keyof typeof emptySearch, string>> = {};
  if (query.lead_id.trim() && !/^[0-9]+$/.test(query.lead_id.trim())) fieldErrors.lead_id = "Lead ID must contain digits only.";
  for (const field of ["lead_id", "agent", "campaign"] as const) {
    if (query[field].length > 100) fieldErrors[field] = "Use 100 characters or fewer.";
    else if (/[\x00-\x1f\x7f]/.test(query[field])) fieldErrors[field] = "Remove line breaks or control characters.";
  }
  const [offset, setOffset] = useState(0);
  const [calls, setCalls] = useState<Call[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [detail, setDetail] = useState<Evaluation | null>(null);
  const [transcript, setTranscript] = useState("");
  const [segments, setSegments] = useState<AudioSegment[]>([]);
  const [speakerStatus, setSpeakerStatus] = useState("idle");
  const [speakerError, setSpeakerError] = useState("");
  const [speakerPreview, setSpeakerPreview] = useState(false);
  const [audioError, setAudioError] = useState("");
  const [playback, setPlayback] = useState({ id: 0, seconds: -1 });
  const audioPlayers = useRef<Record<number, HTMLAudioElement | null>>({});
  const [detailError, setDetailError] = useState("");
  const [transcriptError, setTranscriptError] = useState("");
  const [analysisError, setAnalysisError] = useState("");
  const [summary, setSummary] = useState("");
  const [grade, setGrade] = useState<Analysis | null>(null);
  const [busy, setBusy] = useState("");
  const [reportOpen, setReportOpen] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const pending = useRef(false);
  const revision = useRef(0);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setCounterError("");
    api<Record<string, number>>("/api/v1/transfer-workspace/summary", { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(25000)]) })
      .then(value => { if (!controller.signal.aborted) setCounters(value); })
      .catch(() => { if (!controller.signal.aborted) { setCounters(null); setCounterError("Transfer counters are unavailable. Use Refresh calls to retry."); } });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setListError("");
    const params = new URLSearchParams({ limit: "25", offset: String(offset), view });
    Object.entries(search).forEach(([key, value]) => { if (value.trim()) params.set(key, value.trim()); });
    api<{ items: Call[]; total: number }>(`/api/v1/transfer-workspace/calls?${params}`, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]) })
      .then(value => { if (!controller.signal.aborted) { setCalls(value.items); setTotal(value.total); } })
      .catch(reason => { if (!controller.signal.aborted) setListError(reason.name === "TimeoutError" ? "Call search timed out. Try again." : reason.message || "Unable to load transfer calls."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [search, offset, refresh, view]);

  useEffect(() => {
    const controller = new AbortController();
    revision.current += 1;
    setDetail(null); setTranscript(""); setSegments([]); setAudioError(""); setPlayback({ id: 0, seconds: -1 }); setDetailError(""); setTranscriptError(""); setAnalysisError(""); setSummary(""); setGrade(null);
    if (selected !== null) {
      Promise.allSettled([
        api<Evaluation>(`/api/v1/evaluations/${selected}`, { signal: controller.signal }),
        api<{ text: string; segments?: AudioSegment[]; speaker_preview?: boolean }>(`/api/v1/transfer-workspace/${selected}/transcript`, { signal: controller.signal }),
      ]).then(([item, text]) => {
        if (controller.signal.aborted) return;
        if (item.status === "fulfilled") setDetail(item.value);
        else setDetailError(item.reason.message || "Unable to open this call.");
        if (text.status === "fulfilled") {
          setTranscript(text.value.text); setSpeakerPreview(!!text.value.speaker_preview);
          setSegments((text.value.segments || []).filter(segment => Number.isFinite(segment.start) && Number.isFinite(segment.end) && Number.isFinite(segment.recording_start_seconds) && segment.recording_start_seconds >= 0 && segment.end >= segment.start && !!segment.text?.trim()));
        }
        else setTranscriptError(text.reason.message || "Transcript unavailable.");
      });
    }
    return () => controller.abort();
  }, [selected, refresh]);

  useEffect(() => {
    let cancelled = false;
    setSpeakerStatus("idle"); setSpeakerError(""); setSpeakerPreview(false);
    if (selected !== null) api<{ status: string; message?: string }>(`/api/v1/transfer-workspace/${selected}/speakers`)
      .then(result => { if (!cancelled) { setSpeakerStatus(result.status || "idle"); if (result.status === "failed") setSpeakerError(result.message || "Speaker identification failed."); } }).catch(() => {});
    return () => { cancelled = true; };
  }, [selected]);

  useEffect(() => {
    if (selected === null || speakerStatus !== "processing") return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await api<{ status: string; message?: string }>(`/api/v1/transfer-workspace/${selected}/speakers`);
        if (cancelled) return;
        if (result.status === "completed") { setSpeakerStatus("completed"); setRefresh(value => value + 1); }
        else if (result.status === "failed") { setSpeakerStatus("failed"); setSpeakerError(result.message || "Speaker identification failed."); }
        else timer = setTimeout(poll, 4000);
      } catch { if (!cancelled) { setSpeakerError("Unable to check speaker progress. Refresh the call to reconnect."); setSpeakerStatus("failed"); } }
    }
    void poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [selected, speakerStatus]);

  async function identifySpeakers() {
    if (selected === null || speakerStatus === "processing") return;
    setSpeakerError(""); setSpeakerStatus("processing");
    try {
      const result = await api<{ status: string }>(`/api/v1/transfer-workspace/${selected}/speakers`, { method: "POST" });
      setSpeakerStatus(result.status);
      if (result.status === "completed") setRefresh(value => value + 1);
    } catch (reason) { setSpeakerStatus("failed"); setSpeakerError(reason instanceof Error ? reason.message : "Unable to identify speakers."); }
  }

  function seekAudio(segment: AudioSegment) {
    const player = audioPlayers.current[segment.ingestion_id];
    if (!player) { setAudioError("The recording for this timestamp is unavailable."); return; }
    setAudioError("");
    Object.values(audioPlayers.current).forEach(other => { if (other && other !== player) other.pause(); });
    const seek = () => {
      try {
        player.currentTime = Number.isFinite(player.duration) ? Math.min(segment.recording_start_seconds, player.duration) : segment.recording_start_seconds;
        setPlayback({ id: segment.ingestion_id, seconds: segment.recording_start_seconds });
      } catch { setAudioError("Unable to seek this recording. Try loading the audio first."); }
    };
    if (player.readyState >= 1) seek();
    else { player.addEventListener("loadedmetadata", seek, { once: true }); player.load(); }
    void player.play().catch(() => setAudioError("Playback could not start. Press Play on the selected recording to continue."));
    player.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }

  async function analyze(action: "summary" | "grade") {
    if (pending.current || !canReview || !transcript || selected === null) return;
    const current = revision.current;
    pending.current = true; setBusy(action); setAnalysisError("");
    try {
      const response = await api<{ result: Analysis }>(`/api/v1/transfer-workspace/${selected}/analyze`, {
        method: "POST", body: JSON.stringify({ action }),
      });
      if (revision.current === current) {
        if (action === "summary") setSummary(response.result.summary || "No summary returned.");
        else setGrade(response.result);
      }
    } catch (reason) {
      if (revision.current === current) setAnalysisError(reason instanceof Error ? reason.message : "Analysis failed.");
    } finally { pending.current = false; setBusy(""); }
  }

  return <section className="subpage transfer-workspace">
    <header><h2>Transfer QA</h2><p>Find an XFER call, listen and read its transcript, generate a summary, and test its transfer grade.</p></header>
    <section className="transfer-counters" aria-label="Transfer QA totals" aria-busy={!counters && !counterError}>
      {([
        ["pass_count", "Pass", "Finalized transfer decisions", "✓", "pass"],
        ["fail_count", "Fail", "Finalized transfer decisions", "×", "fail"],
        ["total_candidates", "Transfers", "All XFER candidates", "⇄", "transfers"],
        ["confirmed_xfer", "Call-bound transfer records", "Confirmed call identity", "↗", "bound"],
      ] as const).map(([key, label, description, icon, tone]) => <RegradeHint key={key} label={label} text={`${counterHelp[key]} Select to display these calls below.`} marker={false} metric end={key === "confirmed_xfer"}><button type="button" className={`transfer-counter ${tone}`} aria-pressed={view === cardViews[key]} aria-label={`Show ${viewNames[cardViews[key]]}`} disabled={!!busy || !counters} onClick={() => { setView(cardViews[key]); setQuery({ ...emptySearch }); setSearch({ ...emptySearch }); setSubmitted(false); setOffset(0); setSelected(null); }}>
        <div className="transfer-counter-top"><span>{label}</span><span className="transfer-counter-icon" aria-hidden="true">{icon}</span></div>
        <strong data-transfer-count={key}>{counters?.[key] == null ? "—" : counters[key].toLocaleString()}</strong>
        {(key === "pass_count" || key === "fail_count") && <span className={`transfer-outcome-rate ${tone}`}>
          {counters ? ((counters.pass_count + counters.fail_count) > 0 ? `${(counters[key] / (counters.pass_count + counters.fail_count) * 100).toFixed(1)}% of finalized calls` : "No finalized calls yet") : "—"}
        </span>}
        <small>{description}</small>
      </button></RegradeHint>)}
    </section>
    <p className="transfer-counter-note">Totals cover all transferred calls and do not change with search filters.</p>
    {counters && <p className="transfer-counter-note" role="status">
      {counters.total_candidates.toLocaleString()} transfer candidates · {(counters.finalized ?? counters.pass_count + counters.fail_count).toLocaleString()} finalized decisions.
      {" "}The Pass count is successful decisions, not the number of calls processed.
      {counters.blocked != null && <> {counters.blocked.toLocaleString()} decisions are blocked by evidence or policy.</>}
      {counters.awaiting_adjudication != null && <> {counters.awaiting_adjudication.toLocaleString()} await adjudication; increasing worker concurrency alone will not resolve these decisions.</>}
    </p>}
    {counterError && <p role="alert">{counterError}</p>}
    <form className="transfer-search" noValidate onSubmit={event => { event.preventDefault(); setSubmitted(true); if (Object.keys(fieldErrors).length || busy) return; setOffset(0); setSearch({ ...query }); setSelected(null); setRefresh(value => value + 1); }}>
      <div className="transfer-search-fields">
        {([["lead_id", "Lead ID", "Enter exact lead ID"], ["agent", "Agent", "Agent name or username"], ["campaign", "Campaign", "Campaign name or ID"]] as const).map(([field, label, placeholder]) => <RegradeHint key={field} label={label} text={fieldHelp[field]} marker={false} metric end={field === "campaign"}><label>{label}
          <input name={field} value={query[field]} inputMode={field === "lead_id" ? "numeric" : "text"} disabled={!!busy} aria-invalid={submitted && !!fieldErrors[field]} aria-describedby={submitted && fieldErrors[field] ? `transfer-${field}-error` : undefined} onChange={event => setQuery(value => ({ ...value, [field]: event.target.value }))} placeholder={placeholder} />
          {submitted && fieldErrors[field] && <span id={`transfer-${field}-error`} className="transfer-field-error" role="alert">{fieldErrors[field]}</span>}
        </label></RegradeHint>)}
      </div>
      <p className="transfer-search-help">Fill in any field to search. Multiple fields narrow the results together.</p>
      <RegradeHint label="Search" text="Find calls using the populated fields. Leave all fields blank to show every transferred call." marker={false}><button type="submit" disabled={loading || !!busy}>Search</button></RegradeHint>
      <RegradeHint label="Clear all" text="Clear all search values and validation errors, return to the first page, and show all transferred calls." marker={false}><button type="button" disabled={!!busy} onClick={() => { setSubmitted(false); setView("transfers"); setQuery({ ...emptySearch }); setSearch({ ...emptySearch }); setOffset(0); setSelected(null); setRefresh(value => value + 1); }}>Clear all</button></RegradeHint>
      <RegradeHint label="Refresh calls" text="Reload the current search and page-wide counters. Transfer totals may be cached for up to 30 seconds." marker={false}><button type="button" disabled={loading || !!busy} onClick={() => setRefresh(value => value + 1)}>Refresh calls</button></RegradeHint>
    </form>
    {listError && <p role="alert">{listError}</p>}
    <div className="transfer-columns">
      <section className="panel transfer-call-list" aria-label="Transfer calls" aria-busy={loading}>
        <h3>{viewNames[view]} <span className="transfer-result-count">{total.toLocaleString()}</span></h3>
        {loading ? <p role="status">Loading calls…</p> : listError ? <p>Calls could not be loaded. Use Refresh calls to retry.</p> : !calls.length ? <p>No XFER calls match this search.</p> : calls.map(call => <button type="button" className={`transfer-call ${selected === call.evaluation_id ? "selected" : ""}`} key={call.evaluation_id} disabled={!!busy} onClick={() => setSelected(call.evaluation_id)} aria-pressed={selected === call.evaluation_id}>
          <strong>Lead ID: {call.lead_id || "Unavailable"} · Evaluation ID: {call.evaluation_id}</strong>
          <span>Agent: {call.agent_name || "Unknown agent"}</span>
          <span>Campaign: {call.campaign_id || "Unmapped"} · Call date: {call.call_date || call.call_timestamp}</span>
          <span>Dialer: {call.source_dialer || call.vicidial_system || "Unavailable"} · Disposition: {call.raw_disposition || call.disposition || "XFER"}</span>
          <span>{call.transfer_final_decision ? "Transfer result: " : "Saved QA result: "}{call.transfer_final_decision || call.final_result || call.overall_status || "Not graded"}{call.qa_score != null ? ` · ${call.qa_score}%` : ""}</span>
        </button>)}
        <nav aria-label="Transfer call pages">
          <RegradeHint label="Previous page" text="Show the previous 25 matching calls. Available after the first page." marker={false}><button disabled={loading || !!busy || offset === 0} onClick={() => setOffset(value => Math.max(0, value - 25))}>Previous</button></RegradeHint>
          <span>{total ? `${offset + 1}–${Math.min(offset + 25, total)} of ${total}` : "0 calls"}</span>
          <RegradeHint label="Next page" text="Show the next 25 matching calls while keeping the current search filters." marker={false} end><button disabled={loading || !!busy || offset + 25 >= total} onClick={() => setOffset(value => value + 25)}>Next</button></RegradeHint>
        </nav>
      </section>
      <section className="panel transfer-detail" aria-label="Selected transfer call">
        {selected === null ? <p>Select a call to open its audio, transcript, summary, and grading controls.</p> : detailError ? <><p role="alert">{detailError}</p><button onClick={() => setRefresh(value => value + 1)}>Retry opening call</button></> : !detail ? <p role="status">Opening call…</p> : <>
          <h3>Evaluation ID: {selected}</h3>
          <p>Lead ID: {detail.lead_id || "Unavailable"} · Agent: {detail.agent_name || "Unknown agent"}</p>
          <p>Call ID: {detail.call_uuid} · Dialer: {detail.source_dialer || detail.vicidial_system || "Unavailable"}</p>
          <p>Campaign: {detail.campaign_id || "Unmapped"} · Calibration: {detail.selected_calibration || detail.calibration_program || "Unresolved"}</p>
          {detail.recordings.map(recording => <div key={recording.ingestion_id}><p>{recording.filename}</p><audio ref={node => { audioPlayers.current[recording.ingestion_id] = node; }} controls preload="metadata" src={audioUrl(recording.ingestion_id, recording.playback_token)} onTimeUpdate={event => setPlayback({ id: recording.ingestion_id, seconds: event.currentTarget.currentTime })} onError={() => setAudioError("Audio could not be loaded. Refresh the call and try again.")} /></div>)}
          {audioError && <p role="alert">{audioError}</p>}
          <div className="transfer-actions"><RegradeHint label="Identify speakers" text="Use the local WhisperX/pyannote service on 192.168.10.185 for this call. This can take several minutes. Saved transcripts and grades are preserved; unclear voices stay unresolved." marker={false}><button disabled={!!busy || speakerStatus === "processing" || !detail.recordings.length} onClick={() => void identifySpeakers()}>{speakerStatus === "processing" ? "Identifying speakers…" : "Identify speakers"}</button></RegradeHint></div>
          {speakerStatus === "processing" && <p role="status">Local pyannote is identifying speakers. You can continue browsing while it runs.</p>}
          {speakerError && <p role="alert">{speakerError}</p>}
          {speakerPreview && <p role="status">Speaker-labelled transcript preview from local pyannote. Saved transcripts and grades are unchanged. Unclear voices remain unresolved.</p>}
          <h3>Transcript</h3><p className="transfer-counter-note">Select a timestamp to play that point in the matching recording.</p>
          {transcriptError && <p role="alert">{transcriptError}</p>}
          {segments.length ? <div className="transfer-transcript" aria-label="Timestamped transcript">
            {segments.map((segment, index) => {
              const end = segment.recording_start_seconds + segment.end - segment.start;
              const active = playback.id === segment.ingestion_id && playback.seconds >= segment.recording_start_seconds && playback.seconds < end;
              return <div className={`transfer-segment${active ? " active" : ""}`} key={`${segment.ingestion_id}-${index}`}>
                <RegradeHint label={`Timestamp ${audioTimestamp(segment.start)}`} text="Play from this point in the matching audio recording. Times shown follow the complete call timeline." marker={false}><button type="button" className="transfer-timestamp" aria-label={`Play audio at ${audioTimestamp(segment.start)}`} aria-current={active ? "true" : undefined} onClick={() => seekAudio(segment)}>{audioTimestamp(segment.start)}</button></RegradeHint>
                <div><small>{segment.speaker_role === "agent" ? "Agent" : ["homeowner", "customer"].includes(segment.speaker_role || "") ? "Customer" : segment.speaker_role === "banker" ? "Transfer specialist" : segment.speaker_label || segment.speaker || "Speaker not yet identified"}</small><p>{segment.text}</p></div>
              </div>;
            })}
          </div> : <pre className="transfer-transcript">{transcript || "No transcript available."}</pre>}
          {transcript && <RegradeHint label="Download transcript" text="Download the saved transcript for this selected call as a text file." marker={false}><a href={transcriptUrl(selected)}>Download transcript</a></RegradeHint>}
          <div className="transfer-actions">
            <RegradeHint label="Generate summary" text="Summarize the complete transcript using the configured QA model. Model charges may apply." marker={false}><button disabled={!canReview || !!busy || !transcript} onClick={() => void analyze("summary")}>{busy === "summary" ? "Generating summary…" : "Generate summary"}</button></RegradeHint>
            <RegradeHint label="Grade transfer" text="Run the existing campaign calibration against the complete transcript. Model charges may apply. Saved grades are preserved." marker={false}><button disabled={!canReview || !!busy || !transcript} onClick={() => void analyze("grade")}>{busy === "grade" ? "Grading transfer…" : "Grade transfer"}</button></RegradeHint>
            {onOpenEvaluation && <RegradeHint label="Saved evaluation" text="Open the existing saved evaluation and its review controls. Preview grades do not replace saved results." marker={false} end><button disabled={!!busy} onClick={() => onOpenEvaluation(selected)}>Open saved evaluation / review</button></RegradeHint>}
          </div>
          {!canReview && <p role="status">Sign in with a QA reviewer account to generate summaries and grades.</p>}
          <p>Generated results are previews. They do not replace saved grades or reviewer decisions.</p>
          {analysisError && <p role="alert">{analysisError}</p>}
          <h3>Call summary</h3><p className="transfer-summary">{summary || detail.qa_summary || detail.qa_feedback || "Choose Generate summary to summarize this transcript."}</p>
          {grade && <section aria-label="Transfer grade preview" aria-live="polite">
            <h3>Transfer grade preview: {grade.overall_status || "REVIEW_REQUIRED"}</h3>
            <p>Score: {grade.score == null ? "Unavailable" : `${grade.score}%`} · Rubric: {grade.rubric_version || grade.program || "Unresolved"}</p>
            <p>{grade.summary}</p>{grade.review_reason && <p>{grade.review_reason}</p>}
            {grade.criteria?.map((criterion, index) => <details key={criterion.key || criterion.criterion_id || index} open><summary>{criterion.name || criterion.description || criterion.key || criterion.criterion_id} · {criterionStatus(criterion)}</summary><p>{criterion.rationale || criterion.reason}</p>{typeof criterion.evidence === "string" ? <p>{criterion.evidence}</p> : Array.isArray(criterion.evidence) ? criterion.evidence.map((evidence: { timestamp?: string; excerpt?: string; text?: string; speaker?: string }, evidenceIndex: number) => <blockquote key={evidenceIndex}><strong>{evidence.timestamp || "Time unavailable"}{evidence.speaker ? ` · ${evidence.speaker}` : ""}</strong><p>{evidence.excerpt || evidence.text || "Evidence excerpt unavailable."}</p></blockquote>) : null}</details>)}
          </section>}
        </>}
      </section>
    </div>
    {showReport && <button type="button" aria-expanded={reportOpen} aria-controls="finalized-transfer-report" onClick={() => { setReportLoading(!reportOpen); setReportOpen(value => !value); }}>{reportOpen ? reportLoading ? "Loading finalized transfer report… (click to close)" : "Hide finalized transfer report" : "Show finalized transfer report"}</button>}
    {showReport && reportOpen && <TransferQaReport refreshKey={refresh} onLoadingChange={setReportLoading} />}
  </section>;
}
