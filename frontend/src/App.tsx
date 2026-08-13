import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, audioUrl, transcriptUrl, uploadRecording } from "./api";
import type { CalibrationCriterion, Call, Evaluation, Metrics, ShadowItem } from "./types";

type View = "overview" | "upload" | "calls" | "review" | "ingestion";
const MAX_UPLOAD_BYTES = 1024 * 1024 * 1024;
const MAX_BATCH_FILES = 100;
const FAST_UPLOAD_CONCURRENCY = 8;
const LARGE_FILE_CONCURRENCY = 4;
const LARGE_FILE_THRESHOLD = 100 * 1024 * 1024;

const nav: { id: View; label: string; mark: string }[] = [
  { id: "overview", label: "Overview", mark: "◫" },
  { id: "upload", label: "Upload recordings", mark: "⇧" },
  { id: "calls", label: "Call evaluations", mark: "⌕" },
  { id: "review", label: "Review queue", mark: "◇" },
  { id: "ingestion", label: "Pipeline", mark: "↯" },
];

function scoreClass(score?: number | null) {
  if (score == null) return "neutral";
  if (score >= 80) return "positive";
  if (score < 60) return "negative";
  return "warning";
}

function duration(seconds?: number) {
  if (seconds == null) return "—";
  const mins = Math.floor(seconds / 60);
  return `${mins}:${String(seconds % 60).padStart(2, "0")}`;
}

function Login({ onLogin }: { onLogin: (name: string) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const result = await api<{ username: string }>("/api/v1/auth/login", {
        method: "POST", body: JSON.stringify({ username, password }),
      });
      onLogin(result.username);
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to sign in"); }
    finally { setBusy(false); }
  }
  return <main className="login-shell">
    <section className="login-card">
      <div className="brand-lockup"><span className="brand-glyph">Q</span><div><b>AI QA</b><small>COMMAND CENTER</small></div></div>
      <div className="login-copy"><p className="eyebrow">SECURE OPERATIONS</p><h1>Call quality,<br/>made auditable.</h1><p>Review every interaction with transcript evidence, calibrated scoring, and human oversight.</p></div>
      <form onSubmit={submit}>
        <label>Username<input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /></label>
        <label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" /></label>
        {error && <p className="form-error">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Enter command center"}</button>
      </form>
      <p className="security-note">Protected by a secure, server-managed session.</p>
    </section>
  </main>;
}

function MetricCard({ label, value, detail, tone }: { label: string; value: string; detail: string; tone?: string }) {
  return <article className={`metric-card ${tone || ""} rounded-2xl border-0 bg-white/90 p-6 shadow-sm ring-1 ring-slate-200/70 backdrop-blur transition hover:-translate-y-0.5 hover:shadow-lg`}><p className="font-semibold uppercase tracking-widest text-slate-500">{label}</p><strong className="text-4xl tracking-tight text-slate-950">{value}</strong><span className="text-slate-500">{detail}</span></article>;
}

function OutcomeBadge({ call }: { call: Call }) {
  const outcome = call.overall_status || call.qa_outcome || (call.qa_score == null ? "Not graded" : call.qa_score >= 80 ? "Pass" : "Fail");
  const tone = ["PASS", "PARTIAL_PASS", "Pass"].includes(outcome) ? "positive" : outcome === "FAIL" || outcome === "Fail" ? "negative" : outcome.includes("REVIEW") ? "warning" : "neutral";
  return <span className={`badge ${tone}`}>{outcome.replaceAll("_", " ")}</span>;
}

function CallsTable({ calls, onSelect }: { calls: Call[]; onSelect: (id: number) => void }) {
  return <div className="table-wrap overflow-hidden rounded-2xl border border-slate-200 bg-white"><table><thead className="bg-slate-50/80"><tr><th>Agent</th><th>Program</th><th>Outcome</th><th>Score</th><th>Duration</th><th>Date</th><th></th></tr></thead>
    <tbody>{calls.map(call => <tr key={call.evaluation_id}>
      <td><b>{call.agent_name || "Unidentified agent"}</b><small>{call.lead_phone || call.call_uuid}</small></td>
      <td><span className="program">{call.detected_loan_type || "Unknown"}</span></td>
      <td><OutcomeBadge call={call}/>{call.non_gradable_reason && <small>{call.non_gradable_reason.replaceAll("_", " ")}</small>}</td>
      <td><span className={`score ${scoreClass(call.qa_score)}`}>{call.qa_score == null ? "—" : call.qa_score}</span></td>
      <td>{duration(call.duration_seconds)}</td><td>{call.call_date || "—"}</td>
      <td><button className="icon-button" onClick={() => onSelect(call.evaluation_id)} aria-label="Open evaluation">→</button></td>
    </tr>)}</tbody></table>{!calls.length && <div className="empty">No evaluations found.</div>}</div>;
}

function EvaluationDrawer({ id, reviewer, onClose }: { id: number; reviewer: string; onClose: () => void }) {
  const [item, setItem] = useState<Evaluation | null>(null);
  const [error, setError] = useState("");
  const [notes, setNotes] = useState("");
  const [saved, setSaved] = useState("");
  useEffect(() => { api<Evaluation>(`/api/v1/evaluations/${id}`).then(setItem).catch(err => setError(err.message)); }, [id]);
  let analysis: Record<string, unknown> = {};
  try { analysis = JSON.parse(item?.grading_json || "{}"); } catch { /* retain empty */ }
  const criteria = Array.isArray(analysis.criteria) ? analysis.criteria as (CalibrationCriterion & { points_earned?: number; points_available?: number })[] : [];
  const overallStatus = typeof analysis.overall_status === "string" ? analysis.overall_status : item?.review_status;
  const criticalFailures = Array.isArray(analysis.critical_failures) ? analysis.critical_failures as CalibrationCriterion[] : [];
  const coachingIssues = Array.isArray(analysis.coaching_issues) ? analysis.coaching_issues as CalibrationCriterion[] : [];
  const transcriptionSource = item?.recordings?.slice().reverse().find(recording => recording.transcription_provider || recording.transcription_model);
  async function submitReview(action: string) {
    if (!notes.trim()) { setSaved("Add a review note first."); return; }
    try {
      await api(`/api/v1/evaluations/${id}/review`, {
        method: "POST",
        body: JSON.stringify({
          reviewer, action, notes: notes.trim(),
        }),
      });
      setSaved(`Review marked ${action.replaceAll("_", " ")}.`);
      setNotes("");
    } catch (err) {
      setSaved(err instanceof Error ? err.message : "Unable to save review");
    }
  }
  return <div className="drawer-shade bg-slate-950/70 backdrop-blur-sm" onMouseDown={e => e.target === e.currentTarget && onClose()}><aside className="drawer border-l border-white/10 bg-slate-50 shadow-2xl" style={{ width: "min(1100px, 96vw)" }}>
    <header><div><p className="eyebrow">EVALUATION {id}</p><h2>{item?.agent_name || "Call review"}</h2>{item && <span className="model-pill">Grader: {item.model_name || "Not recorded"}</span>}</div><button className="icon-button" onClick={onClose} aria-label="Close">×</button></header>
    {error && <p className="form-error">{error}</p>}{!item && !error && <div className="loading">Loading evaluation…</div>}
    {item && <>
      <div className="drawer-summary"><MetricCard label="Overall result" value={overallStatus?.replaceAll("_", " ") || "Pending"} detail={item.qa_score == null ? "No applicable score" : `Score ${item.qa_score}`} tone={scoreClass(item.qa_score)}/><MetricCard label="Program" value={(analysis.program as string) || item.detected_loan_type || "Unknown"} detail={(analysis.calibration_version as string) || item.rubric_version || "No calibration version"}/></div>
      {item.recordings?.[0] && <section className="panel"><div className="section-heading"><div><p className="eyebrow">SOURCE AUDIO</p><h3>{item.recordings.length} recording segment{item.recordings.length === 1 ? "" : "s"}</h3></div><span className="model-pill">Transcription: {transcriptionSource?.transcription_provider || "Not recorded"} / {transcriptionSource?.transcription_model || "Not recorded"}</span></div><audio controls preload="metadata" src={audioUrl(item.recordings[0].ingestion_id)} /></section>}
      <section className="panel"><p className="eyebrow">QA SUMMARY</p><p>{item.qa_summary || "No summary available."}</p>{item.qa_feedback && <p className="muted"><b>Coaching:</b> {item.qa_feedback}</p>}</section>
      {!!criticalFailures.length && <section className="panel"><p className="eyebrow">CRITICAL FAILURES</p><div className="criteria-list">{criticalFailures.map((failure, index) => <div className="mb-3 rounded-lg border border-red-200 bg-red-50 p-4" key={failure.criterion_id || index}><b>{failure.criterion_id}: {failure.description}</b><p>{failure.program_rule}</p><small>{failure.timestamp || "Timestamp unavailable"} · {failure.evidence || "Required wording or action was absent from the transcript."}</small></div>)}</div></section>}
      {!!coachingIssues.length && <section className="panel"><p className="eyebrow">COACHING FEEDBACK</p><div className="criteria-list">{coachingIssues.map((issue, index) => <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-4" key={issue.criterion_id || index}><b>{issue.criterion_id}: {issue.description}</b><p>{issue.program_rule}</p><small>{issue.timestamp || "Timestamp unavailable"} · {issue.evidence || issue.rationale || "Coaching opportunity identified."}</small></div>)}</div></section>}
      <section className="panel"><p className="eyebrow">EVIDENCE CHECKLIST</p><div className="criteria-list">{criteria.map((criterion, index) => <details className="group border-b border-slate-200 last:border-0" key={criterion.criterion_id || criterion.key || index}><summary className="grid cursor-pointer list-none grid-cols-[10px_1fr_auto_auto] items-start gap-3 py-4"><span className={`criterion-dot ${criterion.status}`}></span><div><b className="text-sm text-slate-800">{criterion.criterion_id ? `${criterion.criterion_id}: ` : ""}{criterion.description || criterion.name || criterion.key}</b><small className="mt-1 block text-slate-500">{criterion.severity || "requirement"} · Select to review the grading explanation</small></div><span className="text-xs font-extrabold uppercase text-slate-500">{criterion.status?.replaceAll("_", " ")}</span><span className="text-slate-400 transition-transform group-open:rotate-180">⌄</span></summary><div className="mb-4 ml-6 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm"><div><b>{criterion.status === "fail" ? "Why it failed" : "Why this status was assigned"}</b><p className="mt-1 leading-6 text-slate-600">{criterion.rationale || (criterion.status === "fail" ? "No qualifying transcript evidence was found for this requirement." : "The status is based on the transcript evidence below.")}</p></div>{criterion.program_rule && <div><b>Program-specific rule</b><p className="mt-1 leading-6 text-slate-600">{criterion.program_rule}</p></div>}<div><b>Transcript evidence</b><p className="mt-1 leading-6 text-slate-600">{criterion.timestamp ? `${criterion.timestamp} · ` : ""}{criterion.evidence || "No verified transcript quote was recorded."}</p></div>{criterion.points_available != null && <small className="text-slate-500">Points: {criterion.points_earned ?? 0} / {criterion.points_available}</small>}</div></details>)}</div></section>
      <section className="panel transcript-download"><div><p className="eyebrow">TRANSCRIPT</p><p className="muted">Transcripts are kept out of the dashboard view. Download the text file when detailed review is required.</p></div><a className="secondary download-button" href={transcriptUrl(id)} download>Download transcript</a></section>
      <section className="panel"><p className="eyebrow">SUPERVISOR REVIEW</p><textarea className="review-notes" placeholder="Document the evidence behind this decision…" value={notes} onChange={event => setNotes(event.target.value)} /><div className="review-actions"><button className="secondary" onClick={() => submitReview("overridden")}>Override evaluation</button><button className="primary compact" onClick={() => submitReview("approved")}>Approve evaluation</button></div>{saved && <p className="save-note">{saved}</p>}</section>
    </>}
  </aside></div>;
}

function ReviewQueue({ items }: { items: ShadowItem[] }) {
  return <div className="review-grid">{items.map(item => <article className="review-card rounded-2xl border-0 bg-gradient-to-br from-white to-slate-50 p-5 shadow-sm ring-1 ring-slate-200 transition hover:-translate-y-1 hover:shadow-xl" key={item.call_group_id}>
    <div className="review-card-top"><span className="program">{item.primary_program}</span><span className="confidence">{Math.round((item.program_confidence || 0) * 100)}% confidence</span></div>
    <h3>{item.qa_outcome?.replaceAll("_", " ") || "Awaiting outcome"}</h3>
    <p>{item.non_gradable_reason?.replaceAll("_", " ") || item.call_end_reason?.replaceAll("_", " ") || "Classification requires supervisor review."}</p>
    <dl><div><dt>Official</dt><dd>{item.official_score ?? "—"}</dd></div><div><dt>Shadow</dt><dd>{item.shadow_score ?? "—"}</dd></div><div><dt>Hangup</dt><dd>{item.hangup_party || "Unknown"}</dd></div></dl>
    <small>{item.call_group_id}</small>
  </article>)}</div>;
}

function RecordingUpload({ onQueued }: { onQueued: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [agentName, setAgentName] = useState("");
  const [callDate, setCallDate] = useState("");
  const [durationValue, setDurationValue] = useState("");
  const [hangup, setHangup] = useState("");
  const [transferExt, setTransferExt] = useState("");
  const [combine, setCombine] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [current, setCurrent] = useState("");
  const [message, setMessage] = useState("");

  function choose(selected: FileList | File[] | null) {
    const next = Array.from(selected || []);
    if (next.length > MAX_BATCH_FILES) {
      setMessage(`Choose no more than ${MAX_BATCH_FILES} recordings in one batch.`);
      setFiles([]);
      return;
    }
    const invalid = next.find(file => !/\.(mp3|wav)$/i.test(file.name) || file.size > MAX_UPLOAD_BYTES);
    if (invalid) {
      setMessage(`${invalid.name} must be an MP3 or WAV file no larger than 1 GB.`);
      setFiles([]);
      return;
    }
    setFiles(next); setCombine(false); setMessage("");
    //setFiles(next); setCombine(next.length > 1); setMessage("");

    setFiles(next);
    setCombine(false);
    setMessage("");

  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!files.length) { setMessage("Choose at least one MP3 or WAV recording."); return; }
    setBusy(true); setMessage(""); setProgress(0);
    const interactionId = combine ? `react-${crypto.randomUUID()}` : undefined;
    try {
      const perFileProgress = Array(files.length).fill(0) as number[];
      let nextIndex = 0;
      let completed = 0;
      const failures: { file: File; message: string }[] = [];
      const uploadNext = async () => {
        while (nextIndex < files.length) {
          const index = nextIndex++;
          const file = files[index];
          setCurrent(`Uploading ${Math.min(files.length, completed + 1)} of ${files.length}`);
          try {
            await uploadRecording(file, {
              agentName, callDate, duration: durationValue, hangup, transferExt, interactionId,
              segmentNumber: combine ? index + 1 : undefined,
              totalSegments: combine ? files.length : undefined,
            }, filePercent => {
              perFileProgress[index] = filePercent;
              setProgress(Math.round(perFileProgress.reduce((sum, value) => sum + value, 0) / files.length));
            });
            completed += 1;
          } catch (error) {
            failures.push({ file, message: error instanceof Error ? error.message : "Upload failed" });
            perFileProgress[index] = 100;
            setProgress(Math.round(perFileProgress.reduce((sum, value) => sum + value, 0) / files.length));
          }
          setCurrent(`${completed} of ${files.length} uploaded`);
        }
      };
      const uploadConcurrency = files.some(file => file.size >= LARGE_FILE_THRESHOLD)
        ? LARGE_FILE_CONCURRENCY
        : FAST_UPLOAD_CONCURRENCY;
      await Promise.all(Array.from({ length: Math.min(uploadConcurrency, files.length) }, uploadNext));

    const interactionId = combine
  ? `react-${Date.now()}-${Math.random().toString(36).slice(2)}`
  : undefined;

try {
  for (let index = 0; index < files.length; index++) {
    const file = files[index];

    setCurrent(file.name);

    console.log("[MULTIPART] Uploading segment", {
      index: index,
      filename: file.name,
      segmentNumber: index + 1,
      totalSegments: files.length,
      interactionId: interactionId,
      combine: combine,
    });

    await uploadRecording(
      file,
      {
        agentName,
        callDate,
        duration: durationValue,
        hangup,
        transferExt,
        interactionId,

        segmentNumber: combine
          ? index + 1
          : undefined,

        totalSegments: combine
          ? files.length
          : undefined,
      },
      filePercent =>
        setProgress(
          Math.round(
            ((index + filePercent / 100) / files.length) * 100
          )
        )
    );
  }
      setProgress(100); setCurrent("");
      if (failures.length) {
        setMessage(`${completed} queued; ${failures.length} failed. Retry: ${failures.map(item => item.file.name).join(", ")}`);
        setFiles(failures.map(item => item.file));
      } else {
        setMessage(`${files.length} recording${files.length === 1 ? "" : "s"} queued for processing.`);
        setFiles([]);
      }
      onQueued();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Upload failed");
    } finally { setBusy(false); }
  }

  return <section className="section-block upload-page rounded-3xl border-0 bg-white/90 p-8 shadow-xl shadow-slate-200/40 ring-1 ring-slate-200/70">
    <div className="section-heading"><div><p className="eyebrow">SECURE INGESTION</p><h2>Upload call recordings</h2><p className="muted">Up to 100 MP3 or WAV recordings per batch and 1 GB per file. Recordings use an adaptive eight-file pipeline with live progress and per-file retry.</p></div><span className="model-pill">Accelerated upload</span></div>
    <form onSubmit={submit}>
      <label className="drop-zone rounded-2xl border-2 border-dashed border-blue-300 bg-gradient-to-br from-blue-50 to-cyan-50 hover:border-blue-500 hover:shadow-lg" onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); if (!busy) choose(Array.from(event.dataTransfer.files)); }}><input type="file" accept=".mp3,.wav,audio/mpeg,audio/wav" multiple onChange={event => choose(event.target.files)} disabled={busy}/><span className="upload-mark bg-blue-600 text-white shadow-lg shadow-blue-200">⇧</span><b>Choose up to 100 recordings</b><small>or drag them here · 1 GB maximum per file</small></label>
      {!!files.length && <div className="file-list">{files.map(file => <div key={`${file.name}-${file.size}`}><span>{file.name}</span><small>{(file.size / 1024 / 1024).toFixed(1)} MB</small></div>)}</div>}
      {files.length > 1 && <label className="check-row"><input type="checkbox" checked={combine} onChange={event => setCombine(event.target.checked); /> ... </label> }}; setCombine(event.target.checked); }}/><span><b>Segments of the same conversation</b><small>Transcribe separately, then combine and grade as one call.</small></span></label>}
      <div className="upload-fields"><label>Agent name<input value={agentName} onChange={event => setAgentName(event.target.value)} placeholder="Optional"/></label><label>Call date<input type="date" value={callDate} onChange={event => setCallDate(event.target.value)}/></label><label>Duration (seconds)<input type="number" min="1" max="86400" value={durationValue} onChange={event => setDurationValue(event.target.value)} placeholder="Detect automatically"/></label><label>Hangup source<select value={hangup} onChange={event => setHangup(event.target.value)}><option value="">Unknown</option><option>Agent</option><option>Customer</option><option>System</option></select></label><label>Transfer destination<input value={transferExt} onChange={event => setTransferExt(event.target.value)} placeholder="Optional"/></label></div>
      {busy && <div className="upload-progress"><div><span>{current || "Finishing upload"}</span><b>{progress}%</b></div><progress max="100" value={progress}/></div>}
      {message && <p className={message.includes("failed") ? "form-error" : message.includes("queued") ? "upload-success" : "form-error"}>{message}</p>}
      <button className="primary upload-submit" disabled={busy || !files.length}>{busy ? "Uploading…" : `Upload and queue${files.length ? ` ${files.length}` : ""}`}</button>
    </form>
  </section>;
}

//onChange={event => setCombine(event.target.checked)}

export default function App() {
  const [user, setUser] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);
  const [view, setView] = useState<View>("overview");
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [calls, setCalls] = useState<Call[]>([]);
  const [shadow, setShadow] = useState<ShadowItem[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  const loadDashboard = useCallback(async () => {
    try {
      const [m, c, s] = await Promise.all([api<Metrics>("/api/v1/metrics"), api<{ items: Call[] }>("/api/v1/calls?limit=100"), api<{ items: ShadowItem[] }>("/api/v1/non-idr-shadow?limit=100")]);
      setMetrics(m); setCalls(c.items); setShadow(s.items); setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setUser(null);
      else setError(err instanceof Error ? err.message : "Unable to refresh dashboard");
    }
  }, []);
  useEffect(() => { api<{ username: string }>("/api/v1/auth/me").then(r => setUser(r.username)).catch(() => {}).finally(() => setChecking(false)); }, []);
  useEffect(() => {
    if (!user) return;
    // Reserve the browser's per-host connections for active audio transfers.
    // Refresh immediately after the batch is queued instead of polling here.
    if (view === "upload") return;
    loadDashboard();
    const refreshTimer = window.setInterval(loadDashboard, 5000);
    return () => window.clearInterval(refreshTimer);
  }, [user, view, loadDashboard]);

  const filtered = useMemo(() => calls.filter(call => `${call.agent_name} ${call.detected_loan_type} ${call.lead_phone}`.toLowerCase().includes(query.toLowerCase())), [calls, query]);
  const ingestionTotal = metrics?.ingestion.reduce((sum, item) => sum + Number(item.count), 0) || 0;
  async function signOut() { await api("/api/v1/auth/logout", { method: "POST" }); setUser(null); }
  if (checking) return <div className="app-loading">Preparing command center…</div>;
  if (!user) return <Login onLogin={setUser}/>;

  return <div className="app-shell min-h-screen bg-slate-100 text-slate-900 antialiased">
    <aside className="sidebar border-r border-white/10 bg-gradient-to-b from-slate-950 via-slate-900 to-blue-950 shadow-2xl"><div className="brand-lockup"><span className="brand-glyph border-cyan-400/50 bg-cyan-400/10 text-cyan-300 shadow-inner">Q</span><div><b>AI QA</b><small>COMMAND CENTER</small></div></div><nav>{nav.map(item => <button className={`${view === item.id ? "active bg-white/10 text-white shadow-lg ring-1 ring-white/10" : "hover:bg-white/5 hover:text-white"}`} onClick={() => setView(item.id)} key={item.id}><span>{item.mark}</span>{item.label}{item.id === "review" && shadow.filter(x => x.manual_review_required).length > 0 && <em>{shadow.filter(x => x.manual_review_required).length}</em>}</button>)}</nav><div className="sidebar-foot"><div className="avatar bg-gradient-to-br from-blue-500 to-cyan-400 text-white shadow-lg">{user.slice(0, 2).toUpperCase()}</div><div><b>{user}</b><small>QA Administrator</small></div><button onClick={signOut} aria-label="Sign out">↪</button></div></aside>
    <main className="workspace min-h-screen bg-[radial-gradient(circle_at_top_right,_rgba(59,130,246,0.12),_transparent_32%)]"><header className="topbar rounded-2xl border border-white/70 bg-white/70 px-6 py-4 shadow-sm backdrop-blur-xl"><div><p className="eyebrow text-blue-600">OPERATIONS / {view.toUpperCase()}</p><h1 className="tracking-tight text-slate-950">{nav.find(item => item.id === view)?.label}</h1></div><div className="system-state ring-1 ring-emerald-200"><span></span>Pipeline operational</div></header>
      {error && <div className="alert">{error}</div>}
      {view === "upload" && <RecordingUpload onQueued={loadDashboard}/>} 
      {view === "overview" && <><section className="metrics"><MetricCard label="Evaluated calls" value={`${metrics?.evaluations.total || 0}`} detail="Auditable call records"/><MetricCard label="Pass rate" value={`${Math.round(metrics?.evaluations.pass_rate || 0)}%`} detail="Pass and partial pass receive credit" tone="positive"/><MetricCard label="Needs review" value={`${metrics?.evaluations.needs_review || 0}`} detail="Supervisor action" tone="warning"/><MetricCard label="Ingestion queue" value={`${ingestionTotal}`} detail="Across all statuses"/></section><section className="section-block rounded-3xl border-0 bg-white/90 p-7 shadow-lg shadow-slate-200/40 ring-1 ring-slate-200/70"><div className="section-heading"><div><p className="eyebrow text-blue-600">LATEST ACTIVITY</p><h2>Recent evaluations</h2></div><button className="text-button" onClick={() => setView("calls")}>View all calls →</button></div><CallsTable calls={calls.slice(0, 8)} onSelect={setSelected}/></section></>}
      {view === "calls" && <section className="section-block"><div className="toolbar"><div><p className="eyebrow">AUDIT LEDGER</p><h2>{filtered.length} call evaluations</h2></div><label className="search"><span>⌕</span><input placeholder="Search agent, program, or caller" value={query} onChange={e => setQuery(e.target.value)}/></label></div><CallsTable calls={filtered} onSelect={setSelected}/></section>}
      {view === "review" && <section className="section-block"><div className="section-heading"><div><p className="eyebrow">HUMAN OVERSIGHT</p><h2>Non-IDR review queue</h2><p className="muted">Uncertain classifications and non-gradable outcomes stay outside official scoring until reviewed.</p></div></div><ReviewQueue items={shadow}/></section>}
      {view === "ingestion" && <section className="section-block"><div className="section-heading"><div><p className="eyebrow">PIPELINE HEALTH</p><h2>Recording ingestion</h2></div><span className="model-pill">Local Whisper transcription</span></div><div className="pipeline-grid">{metrics?.ingestion.map(item => <article key={item.status}><span className={`pipeline-dot ${item.status}`}></span><div><b>{item.status.replaceAll("_", " ")}</b><small>Recording status</small></div><strong>{item.count}</strong></article>)}</div><div className="architecture-note"><p className="eyebrow">TRANSCRIPTION ROUTE</p><h3>Local Whisper → grouped transcript → QA engine</h3><p>Speech-to-text runs locally in the protected Python worker using the persistent small.en model. OpenAI remains configured only for QA grading.</p></div></section>}
    </main>{selected != null && <EvaluationDrawer id={selected} reviewer={user} onClose={() => setSelected(null)}/>}</div>;
}
