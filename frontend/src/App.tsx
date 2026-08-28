import { FormEvent, useEffect, useRef, useState } from "react";
import { api, audioUrl, transcriptUrl } from "./api";


import type {
  Call,
  ConnectorHealth,
  Dashboard,
  Evaluation,
  FilterOptions,
  MetricPoint,
  SystemStatus,
  RegradeJob,
  TranscriptSegment,
} from "./types";

type Page = "overview" | "evaluations" | "review" | "intake" | "regrade";

type Filters = {
  dialer: string;
  campaign: string;
  client: string;
  team: string;
  agent: string;
  result: string;
  raw_disposition: string;
  canonical_disposition: string;
  disposition_resolution_status: string;
  date_from: string;
  date_to: string;
  q: string;
};

// only print the valid dialers
const VALID_DIALERS = [
  "vicidial_red",
  "vicidial_green",
  "vicidial_blue",
] as const;
const DIALER_LABELS: Record<string, string> = {
  vicidial_red: "Red Vici (VA)",
  vicidial_green: "Green Vici (Mortgage)",
  vicidial_blue: "Blue Vici (Debt)",
};

const emptyFilters: Filters = {
  dialer: "all",
  campaign: "all",
  client: "all",
  team: "all",
  agent: "all",
  result: "all",
  raw_disposition: "all",
  canonical_disposition: "all",
  disposition_resolution_status: "all",
  date_from: "",
  date_to: "",
  q: "",
};
const emptyDashboard: Dashboard = {
  sample_data: false,
  summary: {
    total: 0, pass_rate: 0, fail_rate: 0, review_rate: 0,
    hangup_count: 0, hangup_rate: 0, average_score: null,
    successfully_transferred_graded: 0, transfer_no_pickup: 0,
    hangup_on_transfer: 0, disposition_unresolved: 0, excluded_non_xfer: 0,
  },
  over_time: [], by_client: [], by_campaign: [], by_dialer: [], by_agent: [],
  by_team: [], by_calibration: [], by_disposition: [], calibrations: [],
};
function Login({ done }: { done: (u: string, canReview: boolean) => void }) {
  const [u, setU] = useState("admin"),
    [p, setP] = useState(""),
    [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const authenticated = await api<{ username: string; can_review: boolean }>("/api/v1/auth/login", {
            method: "POST",
            body: JSON.stringify({ username: u, password: p }),
          });
      done(authenticated.username, authenticated.can_review);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    }
  }
  return (
    <main className="login-shell">
      <section className="login-card">
        <div className="brand-lockup">
          <span className="brand-glyph">Q</span>
          <div>
            <b>AI QA</b>
            <small>ENTERPRISE COMMAND CENTER</small>
          </div>
        </div>
        <div className="login-copy">
          <p className="eyebrow">SECURE OPERATIONS</p>
          <h1>Quality intelligence for every transferred call.</h1>
          <p>
            Review calibrated evidence, pipeline health, and agent performance
            from one controlled workspace.
          </p>
        </div>
        <form onSubmit={submit}>
          <label>
            Username
            <input value={u} onChange={(e) => setU(e.target.value)} />
          </label>
          <label>
            Password
            <input
              type="password"
              value={p}
              onChange={(e) => setP(e.target.value)}
            />
          </label>
          {error && <p className="form-error">{error}</p>}
          <button className="primary">Sign in</button>
        </form>
      </section>
    </main>
  );
}
function Badge({ value }: { value: string }) {
  const tone = value.includes("PASS")
    ? "positive"
    : value === "FAIL"
      ? "negative"
      : value.includes("REVIEW")
        ? "warning"
        : "neutral";
  return <span className={`badge ${tone}`}>{value.replaceAll("_", " ")}</span>;
}
function Metric({
  label,
  value,
  detail,
  tone = "",
}: {
  label: string;
  value: string;
  detail: string;
  tone?: string;
}) {
  return (
    <article className={`metric-card ${tone}`}>
      <p>{label}</p>
      <strong>{value}</strong>
      <span>{detail}</span>
    </article>
  );
}
function Bars({ title, items }: { title: string; items: MetricPoint[] }) {
  const max = Math.max(...items.map((x) => x.count), 1);
  return (
    <section className="chart-panel">
      <div className="chart-title">
        <p className="eyebrow">ANALYTICS</p>
        <h3>{title}</h3>
      </div>
      <div className="bar-list">
        {items.slice(0, 8).map((item) => (
          <div className="bar-row" key={item.label}>
            <span title={item.label}>{item.label}</span>
            <div>
              <i style={{ width: `${(item.count / max) * 100}%` }} />
            </div>
            <b>{item.count}</b>
          </div>
        ))}
      </div>
    </section>
  );
}
function Trend({ items }: { items: MetricPoint[] }) {
  const max = Math.max(...items.map((x) => x.count), 1);
  return (
    <section className="chart-panel trend-panel">
      <div className="chart-title">
        <p className="eyebrow">VOLUME</p>
        <h3>Calls graded over time</h3>
      </div>
      <div className="trend-bars">
        {items.map((item) => (
          <div key={item.label}>
            <i
              style={{ height: `${Math.max(10, (item.count / max) * 100)}%` }}
            />
            <span>{item.label}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
function Filters({
  filters,
  setFilters,
  options,
  page,
  setPage,
}: {
  filters: Filters;
  setFilters: (f: Filters) => void;
  options: FilterOptions;
  page: Page;
  setPage: (page: Page) => void;
}) {
  const set = (key: keyof Filters, value: string) =>
    setFilters({ ...filters, [key]: value });
  const select = (key: keyof Filters, label: string, values: string[]) => (
    <label>
      {label}
      <select value={filters[key]} onChange={(e) => set(key, e.target.value)}>
        <option value="all">All</option>
        {values.map((value) => (
          <option key={value} value={value}>
            {DIALER_LABELS[value] || value
                .replaceAll("_", " ")
                .replace(/\b\w/g, (c) => c.toUpperCase())}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <aside className="sidebar">
      <div className="brand-lockup">
        <span className="brand-glyph">Q</span>
        <div>
          <b>AI QA Command</b>
          <small>Center</small>
        </div>
        <button className="workspace-add" aria-label="Add workspace">+</button>
      </div>
      <nav className="workspace-nav" aria-label="Workspace">
        <p className="eyebrow">WORKSPACE</p>
        <button className={page === "overview" ? "active" : ""} onClick={() => setPage("overview")}>Overview</button>
        <button className={page === "evaluations" ? "active" : ""} onClick={() => setPage("evaluations")}>Call evaluations</button>
        <button className={page === "review" ? "active" : ""} onClick={() => setPage("review")}>Human review</button>
        <button className={page === "intake" ? "active" : ""} onClick={() => setPage("intake")}>Dialer intake</button>
        <button className={page === "regrade" ? "active" : ""} onClick={() => setPage("regrade")}>Timestamp regrading</button>
      </nav>
      <div className="sidebar-heading">
        <p className="eyebrow">FILTERS</p>
        <button onClick={() => setFilters(emptyFilters)}>Clear</button>
      </div>
      {select("client", "Client", options.clients)}
      {select("dialer", "Dialer", [...VALID_DIALERS])}
      {select("campaign", "Campaign", options.campaigns)}
      {select("agent", "Agent", options.agents)}
      {select("team", "Team", options.teams)}
      {select("result", "Grade / status", options.results)}
      {select("raw_disposition", "Raw disposition", options.raw_dispositions)}
      {select("canonical_disposition", "Canonical disposition", options.canonical_dispositions)}
      {select("disposition_resolution_status", "Disposition resolution", options.disposition_resolution_statuses)}
      <label>
        Search by Lead ID or Phone Number
        <span className="search-control">
          <input
            type="search"
            value={filters.q}
            placeholder="Search by Lead ID or Phone Number"
            onChange={(event) => set("q", event.target.value)}
          />
          {filters.q && <button type="button" onClick={() => set("q", "")} aria-label="Clear search">Clear</button>}
        </span>
      </label>
      <label>Date from<input type="date" value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} /></label>
      <label>Date to<input type="date" value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} /></label>
      <small className="filter-caption">Showing all evaluations</small>
      <div className="sidebar-foot">
        <span className="sidebar-avatar">QA</span>
        <span><b>QA Administrator</b><small>Enterprise workspace</small></span>
      </div>
    </aside>
  );
}
function Calls({
  items,
  onOpen,
}: {
  items: Call[];
  onOpen: (id: number) => void;
}) {
  return (
    <section className="section-block">
      <div className="section-heading">
        <div>
          <p className="eyebrow">RECORDINGS</p>
          <h2>Transferred calls</h2>
        </div>
        <span className="muted">{items.length} results</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Client</th>
              <th>Phone</th>
              <th>Dialer / campaign</th>
              <th>Agent / team</th>
              <th>Date</th>
              <th>Disposition</th>
              <th>Score</th>
              <th>Result</th>
              <th>Calibration</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((call) => (
              <tr
                key={call.evaluation_id}
                onClick={() => onOpen(call.evaluation_id)}
              >
                <td>
                  <b>{call.client || "Unmapped Client"}</b>
                  <small>{call.lead_id || call.call_uuid}</small>
                </td>
                <td>{call.lead_phone || "***"}</td>
                <td>
                  {call.vicidial_system && <i>{call.vicidial_system}</i>}
                  <small>{call.campaign_id || "Unknown campaign"}</small>
                </td>
                <td>
                  {call.agent_name || "Unknown"}
                  <small>{call.user_group || "Unassigned"}</small>
                </td>
                <td>
                  {call.call_date || "-"}
                  <small>
                    {call.duration_seconds
                      ? `${Math.round(call.duration_seconds / 60)} min`
                      : "-"}
                  </small>
                </td>
                <td>{call.transfer_status || "XFER"}</td>
                <td>{call.qa_score == null ? "-" : call.qa_score}</td>
                <td>
                  <Badge value={call.final_result || call.overall_status || "PROCESSING"} />
                </td>
                <td>{call.calibration_program || "Unmapped"}</td>
                <td>
                  <button className="icon-button" aria-label="Open recording">
                    →
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!items.length && (
          <div className="empty">No matching recordings found.</div>
        )}
      </div>
    </section>
  );
}

function PageIntro({ title, copy, icon = "Q" }: { title: string; copy: string; icon?: string }) {
  return <div className="page-intro"><span className="hero-glyph">{icon}</span><div><h2>{title}</h2><p>{copy}</p></div></div>;
}

function EvaluationRows({ items, onOpen }: { items: Call[]; onOpen: (id: number) => void }) {
  return <div className="evaluation-list">
    {items.map((call) => <button className="evaluation-row" key={call.evaluation_id} onClick={() => onOpen(call.evaluation_id)}>
      <span className="call-mark">{(call.calibration_program || call.client || "QA").slice(0, 2).toUpperCase()}</span>
      <span className="call-copy"><b>{call.lead_id ? `Lead ${call.lead_id}` : "Recorded call"} · {call.agent_name || "Unknown agent"}</b><small>{call.non_gradable_reason_detail || call.review_reason || call.processing_error || call.non_gradable_reason || (call.overall_status ? `${call.overall_status.replaceAll("_", " ").toLowerCase()} evaluation with auditable transcript evidence.` : "Evaluation is processing or unavailable; no grade has been saved yet.")}</small><span className="call-tags"><i>Client: {call.client || "Unmapped"}</i><i>{call.vicidial_system || "Unknown dialer"}</i><i>{call.campaign_id || "Unknown campaign"}</i><i>{call.user_group || "Unassigned team"}</i></span></span>
      <Badge value={call.final_result || call.overall_status || "PROCESSING"} />
    </button>)}
    {!items.length && <div className="empty">No calls match the current filters.</div>}
  </div>;
}

// fixes the 'sync now' refresh issue
function IntakePage() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [connectors, setConnectors] = useState<ConnectorHealth | null>(null);
  const [loadError, setLoadError] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState("");

  const load = async () => {
    try {
      const timestamp = Date.now();

      const [system, health] = await Promise.all([
        api<SystemStatus>(`/api/v1/system/status?t=${timestamp}`),
        api<ConnectorHealth>(`/api/v1/connectors/health?t=${timestamp}`),
      ]);

      setStatus(system);
      setConnectors(health);
      setLoadError("");
    } catch (e) {
      setLoadError(
        e instanceof Error ? e.message : "Status unavailable"
      );
    }
  };

  useEffect(() => {
    load();
  }, []);

  const syncNow = async () => {
    if (syncing) return;

    setSyncing(true);
    setLoadError("");
    setSyncMessage("");

    try {
      await api("/api/v1/connectors/sync", {
        method: "POST",
        body: JSON.stringify({ limit: 5 }),
      });

      await load();

      setSyncMessage("Synced");
    } catch (e) {
      setLoadError(
        e instanceof Error ? e.message : "Sync failed"
      );
      setSyncMessage("");
    } finally {
      setSyncing(false);
    }
  };

  const count = (names: string[]) =>
    status?.queue
      .filter((x) => names.includes(x.status))
      .reduce((sum, x) => sum + x.count, 0) || 0;

  return (
    <section className="subpage">
      <PageIntro
        title="Dialer intake"
        icon="ϟ"
        copy="Recordings move straight from the dialer into the evaluation pipeline—there is no manual upload step."
      />

      <div className={`pipeline-note ${loadError ? "pipeline-error" : ""}`}>
        <b>
          {loadError
            ? "Connection unavailable."
            : syncing
              ? "Syncing..."
              : syncMessage || "Connected and syncing."}
        </b>{" "}

        {loadError ||
          "Eligible transfer calls are continuously discovered, matched, transcribed, and evaluated."}
      </div>

      <div className="connector-heading">
        <h3>Connector health</h3>

        <div>
          <button onClick={syncNow} disabled={syncing}>
            {syncing ? "Syncing..." : "Sync now"}
          </button>
        </div>
      </div>

      <div className="pipeline-steps">
        {[
          [
            "1",
            "Discover transferred calls",
            "Find eligible transfer activity across configured campaigns.",
          ],
          [
            "2",
            "Match the recording",
            "Resolve each call by system, lead, and unique call identity.",
          ],
          [
            "3",
            "Transcribe and evaluate",
            "Create an auditable transcript and categorical QA result.",
          ],
        ].map(([n, title, copy]) => (
          <div key={n}>
            <span>{n}</span>

            <p>
              <b>{title}</b>
              <small>{copy}</small>
            </p>

            <strong>{loadError ? "CHECK" : "ACTIVE"}</strong>
          </div>
        ))}
      </div>

      <div className="intake-metrics">
        <Metric
          label="Processing"
          value={String(status?.active || 0)}
          detail=""
        />

        <Metric
          label="Downloaded"
          value={String(
            count(["downloaded", "completed", "graded"])
          )}
          detail=""
        />

        <Metric
          label="Needs retry"
          value={String(status?.failed || 0)}
          detail=""
          tone="negative"
        />

        <Metric
          label="Stale"
          value={String(status?.stale || 0)}
          detail=""
        />
      </div>
    </section>
  );
}

// Timestamp helper for call evaluations
function formatTimestamp(seconds?: number | null) {
  if (seconds == null || Number.isNaN(seconds)) {
    return "--:--";
  }

  const total = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(total / 60);
  const secs = total % 60;

  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

function formatSpeaker(value?: string | number | null) {
  if (value === null || value === undefined || value === "") {
    return "Speaker";
  }

  const speaker = String(value).trim();
  const normalized = speaker.toLowerCase();

  if (
    normalized === "unknown" ||
    normalized === "unknown speaker" ||
    normalized === "unknown caller" ||
    normalized === "none" ||
    normalized === "null"
  ) {
    return "Speaker";
  }

  // Numeric diarization values: 0, 1, 2...
  if (/^\d+$/.test(speaker)) {
    return `Speaker ${speaker}`;
  }

  // Normalize values such as "speaker 0" or "Speaker 1".
  const speakerMatch = speaker.match(/^speaker\s*(\d+)$/i);

  if (speakerMatch) {
    return `Speaker ${speakerMatch[1]}`;
  }

  return speaker;
}

function RegradePage() {
  const [job, setJob] = useState<RegradeJob>({ status: "not_started", counts: {} });
  const [message, setMessage] = useState("");
  const refresh = () => api<RegradeJob>("/api/v1/admin/regrade").then(setJob).catch(() => {});
  useEffect(() => { refresh(); const timer = window.setInterval(refresh, 3000); return () => window.clearInterval(timer); }, []);
  async function start(sample: boolean) {
    setJob(await api<RegradeJob>("/api/v1/admin/regrade", { method: "POST", body: JSON.stringify({ batch_size: 10, sample }) }));
    setMessage(sample ? "Representative sample queued." : "Full eligible regrade queued.");
  }
  async function action(value: string) {
    if (!job.job_id) return;
    await api(`/api/v1/admin/regrade/${job.job_id}/action`, { method: "POST", body: JSON.stringify({ action: value }) });
    refresh();
  }
  const count = (name: string) => Number(job.counts?.[name] || 0);
  return <section className="subpage">
    <PageIntro title="Timestamp evidence regrading" copy="Safely regrade XFER calls with validated Whisper segment evidence and preserved audit history." />
    <div className="summary-grid">
      <Metric label="Eligible" value={String(job.eligible_recordings || 0)} detail={`of ${job.total_recordings || 0} recordings`} />
      <Metric label="Progress" value={`${job.progress_percentage || 0}%`} detail={job.status.replaceAll("_", " ")} />
      <Metric label="Completed" value={String(count("completed"))} detail={`${count("review_required")} review required`} />
      <Metric label="Failed" value={String(count("failed"))} detail={`${count("queued")} queued · ${count("processing")} processing`} />
    </div>
    <section className="panel">
      <h3>Regrade controls</h3>
      <p>Run and validate a representative sample before starting the complete eligible population.</p>
      <div className="review-actions">
        <button className="primary" onClick={() => start(true)}>Start sample</button>
        <button onClick={() => action("pause")}>Pause</button>
        <button onClick={() => action("resume")}>Resume</button>
        <button onClick={() => action("retry_failed")}>Retry failed</button>
        <button onClick={() => start(false)}>Start full regrade</button>
      </div>
      {message && <p className="success-text">{message}</p>}
    </section>
  </section>;
}

function Drawer({
  id,
  canReview,
  onReviewed,
  close,
}: {
  id: number;
  canReview: boolean;
  onReviewed: () => void;
  close: () => void;
}) {
  const [item, setItem] = useState<Evaluation | null>(null),
    [segments, setSegments] = useState<TranscriptSegment[]>([]),
    [notes, setNotes] = useState(""),
    [message, setMessage] = useState(""),
    [reviewError, setReviewError] = useState(false),
    [savingReview, setSavingReview] = useState(false);

    // Audio player used by timestamp/evidence playback
  const audioRef = useRef<HTMLAudioElement | null>(null);

 function playSegment(start?: number | null, end?: number | null) {
  const audio = audioRef.current;

  if (!audio || start == null) {
    console.log("No audio player or timestamp available", {
      audio,
      start,
      end,
    });
    return;
  }

  const playFrom = Math.max(0, Number(start) - 2);
  const playUntil = Math.max(
    playFrom + 3,
    Number(end ?? start + 6) + 2,
  );

  console.log("Playing timestamp:", {
    start,
    end,
    playFrom,
    playUntil,
  });

  audio.currentTime = playFrom;

  const stopPlayback = () => {
    if (audio.currentTime >= playUntil) {
      audio.pause();
      audio.removeEventListener("timeupdate", stopPlayback);
    }
  };

  audio.addEventListener("timeupdate", stopPlayback);

  void audio.play();
}

  const audioPlayers = useRef<Record<number, HTMLAudioElement | null>>({});
  function seekEvidence(evidence: any) {
    const id = Number(evidence.ingestion_id || item?.recordings?.[0]?.ingestion_id);
    const player = audioPlayers.current[id];
    if (!player) return;
    player.currentTime = Number(evidence.seek_seconds ?? evidence.start_seconds ?? 0);
    void player.play();
  }
  useEffect(() => {
    Promise.all([
      api<Evaluation>(`/api/v1/evaluations/${id}`),
      api<{ items: TranscriptSegment[] }>(`/api/v1/evaluations/${id}/segments`).catch(() => ({ items: [] })),
    ]).then(([evaluation, transcript]) => {
      setItem(evaluation);
      setSegments(transcript.items);
    });
  }, [id]);
  async function review(decision: "PASS" | "FAIL") {
    const reason = notes.trim();
    if (reason.length < 3) {
      setReviewError(true);
      setMessage("Enter a short review reason before saving.");
      return;
    }
    setSavingReview(true);
    setMessage("");
    setReviewError(false);
    try {
      await api(`/api/v1/evaluations/${id}/review`, {
        method: "POST",
        body: JSON.stringify({ decision, reason }),
      });
      const refreshed = await api<Evaluation>(`/api/v1/evaluations/${id}`);
      setItem(refreshed);
      setNotes("");
      setMessage(`Review saved. Final result: ${decision}.`);
      onReviewed();
    } catch (error) {
      setReviewError(true);
      setMessage(error instanceof Error ? error.message : "Review could not be saved.");
    } finally {
      setSavingReview(false);
    }
  }

  let criteria: any[] = [];
  try {
    criteria = JSON.parse(item?.grading_json || "{}").criteria || [];
  } catch {}
  return (
    <div
      className="drawer-shade"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <aside className="drawer">
        <header>
          <div>
            <p className="eyebrow">RECORDING DETAIL</p>
            <h2>{item?.client || item?.agent_name || "Evaluation"}</h2>
          </div>
          <button className="icon-button" onClick={close}>
            ×
          </button>
        </header>
        {!item ? (
          <div className="loading">Loading evaluation...</div>
        ) : (
          <>
            <div className="drawer-summary">
              <Metric
                label="Result"
                value={(item.final_result || item.overall_status || "PROCESSING").replaceAll(
                  "_",
                  " ",
                )}
                detail={
                  item.qa_score == null ? "No score" : `Score ${item.qa_score}`
                }
              />
              <Metric
                label="Calibration"
                value={item.selected_calibration || item.calibration_key || item.calibration_program || "Unknown"}
                detail={item.rubric_version || "Version unavailable"}
              />
            </div>
            <section className="panel metadata-panel">
              <p className="eyebrow">CALIBRATION ROUTING</p>
              <div><span>Lead ID</span><b>{item.lead_id || "Unavailable"}</b></div>
              <div><span>Phone number</span><b>{item.lead_phone || "***"}</b></div>
              <div><span>Source dialer</span><b>{item.source_dialer || item.vicidial_system || "Unknown"}</b></div>
              <div><span>Campaign / list</span><b>{item.campaign_id || "—"} / {item.list_id || "—"}</b></div>
              <div><span>Selected calibration</span><b>{item.selected_calibration || item.calibration_program || "Unknown"}</b></div>
              <div><span>Selection method</span><b>{(item.calibration_selection_method || "Unmapped").replaceAll("_", " ")}</b></div>
              <div><span>Selection reason</span><b>{item.calibration_selection_reason || item.calibration_routing_error || "Unavailable"}</b></div>
              <div><span>Disposition</span><b>{item.disposition || item.transfer_status || "Unavailable"}</b></div>
              <div><span>Raw disposition</span><b>{item.raw_disposition || "Unavailable"}</b></div>
              <div><span>Canonical disposition</span><b>{item.disposition_description || item.canonical_disposition || "Unavailable"}</b></div>
              <div><span>Disposition resolution</span><b>{item.disposition_resolution_status || "Unavailable"}</b></div>
              <div><span>Transcript</span><b>{item.transcript_status || "Unavailable"}{item.transcript_length != null ? ` · ${item.transcript_length} chars` : ""}</b></div>
              <div><span>Grading status</span><b>{item.grading_status || item.overall_status || "Processing"}</b></div>
              {item.non_gradable_reason_code && <div><span>Non-gradable reason</span><b>{item.non_gradable_reason_code.replaceAll("_", " ")}: {item.non_gradable_reason_detail || "No additional detail"}</b></div>}
              {item.calibration_routing_error && <div><span>Routing error</span><b>{item.calibration_routing_error}</b></div>}
            </section>
            {(item.client_names?.length || 0) > 0 && (
              <section className="panel">
                <h3>Associated clients</h3>
                <p>{item.client_names!.join(", ")}</p>
              </section>
            )}
            {item.recordings?.map((recording) => (
              <audio
                 ref={audioRef}
                key={recording.ingestion_id}
                controls
                src={audioUrl(recording.ingestion_id)}
              />
            ))}
            <section className="panel">
              <p className="eyebrow">TIMESTAMPED TRANSCRIPT</p>

              {segments.length ? (
                <div className="timestamped-transcript">
                  {segments.map((segment, index) => (
                    <div className="transcript-row" key={index}>
                     <button
                        type="button"
                        className="transcript-time"
                        onClick={() => playSegment(segment.start, segment.end)}
                        >
                        ▶ {formatTimestamp(segment.start)}
                     </button>
                      <b className="transcript-speaker">
                        {formatSpeaker(segment.speaker)}
                      </b>
                      <span className="transcript-text">{segment.text}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p>No timestamped transcript available.</p>
              )}
            </section>


            <section className="panel">
              <p className="eyebrow">QA SUMMARY</p>
              <p>
                {item.qa_summary || item.qa_feedback || "No summary available."}
              </p>
              <a href={transcriptUrl(id)}>Download transcript</a>
            </section>
            <section className="panel">
              <p className="eyebrow">CRITERIA & EVIDENCE</p>
              {criteria.length ? (
                criteria.map((criterion, index) => (
                  <details key={criterion.key || index} open={index === 0}>
                    <summary>
                      <b>
                        {criterion.name ||
                          criterion.description ||
                          criterion.key}
                      </b>
                      <Badge value={criterion.status || "UNAVAILABLE"} />
                    </summary>
                    <p>{criterion.rationale || criterion.reason || "No explanation recorded."}</p>
                  {Array.isArray(criterion.evidence) && criterion.evidence.length ? (
  criterion.evidence.map((evidence: any, evidenceIndex: number) => (
    <div
      className="evidence-row"
      key={`${evidence.timestamp}-${evidenceIndex}`}
    >
      <button
        className="timestamp-link"
        onClick={() => seekEvidence(evidence)}
      >
        {evidence.timestamp}
      </button>

      <span>
       <b>
  {evidence.speaker &&
  !["unknown", "unknown speaker", "unknown caller", "none", "null"].includes(
    String(evidence.speaker).trim().toLowerCase()
  )
    ? evidence.speaker
    : evidence.role ||
      (evidence.speaker_id != null
        ? `Speaker ${evidence.speaker_id}`
        : "Speaker")}
       </b>
        — “{evidence.excerpt}”
      </span>
    </div>
  ))
) : (
  <p>
    {criterion.evidence_type === "ABSENCE"
      ? criterion.reason ||
        "Required statement was not found in the complete transcript."
      : "No validated timestamped evidence recorded."}
  </p>
)}
                  </details>
                ))
              ) : (
                <p>No criterion results available.</p>
              )}
            </section>
            <section className="panel metadata-panel">
              <p className="eyebrow">METADATA</p>
              {Object.entries(item.metadata || {})
                .filter(([, value]) => value !== null && value !== "")
                .map(([key, value]) => (
                  <div key={key}>
                    <span>{key.replaceAll("_", " ")}</span>
                    <b>{String(value)}</b>
                  </div>
                ))}
            </section>
            {((item.final_result || item.overall_status) === "REVIEW_REQUIRED" && canReview) && (
              <section className="panel review-controls-panel">
                <p className="eyebrow">REVIEW CONTROLS</p>
                <p>Make an authorized final decision. The automated score and result remain unchanged for audit.</p>
                <label htmlFor="manual-review-reason">Review reason</label>
                <textarea
                  id="manual-review-reason"
                  className="review-notes"
                  placeholder="Required: briefly explain the manual decision"
                  value={notes}
                  disabled={savingReview}
                  onChange={(e) => setNotes(e.target.value)}
                />
                <div className="review-actions">
                  <button className="manual-pass" disabled={savingReview || notes.trim().length < 3} onClick={() => review("PASS")}>
                    {savingReview ? "Saving…" : "Mark as Pass"}
                  </button>
                  <button className="manual-fail" disabled={savingReview || notes.trim().length < 3} onClick={() => review("FAIL")}>
                    {savingReview ? "Saving…" : "Mark as Fail"}
                  </button>
                </div>
              </section>
            )}
            {message && <p className={reviewError ? "form-error" : "success-text"}>{message}</p>}
          </>
        )}
      </aside>
    </div>
  );
}
function App() {
  const [user, setUser] = useState<string | null>(null),
    [canReview, setCanReview] = useState(false),
    [checking, setChecking] = useState(true),
    [filters, setFilters] = useState(emptyFilters),
    [options, setOptions] = useState<FilterOptions>({
      dialers: [],
      campaigns: [],
      clients: [],
      teams: [],
      agents: [],
      results: [],
      raw_dispositions: [],
      canonical_dispositions: [],
      disposition_resolution_statuses: [],
      agents_by_team: {},
    }),
    [dashboard, setDashboard] = useState<Dashboard>(emptyDashboard),
    [calls, setCalls] = useState<Call[]>([]),
    [page, setPage] = useState<Page>("overview"),
    [selected, setSelected] = useState<number | null>(null),
    [searchDraft, setSearchDraft] = useState(""),
    [loading, setLoading] = useState(false),
    [rangeDays, setRangeDays] = useState(90),
    [refreshKey, setRefreshKey] = useState(0),
    [error, setError] = useState("");
  useEffect(() => {
    api<{ username: string; can_review: boolean }>("/api/v1/auth/me")
      .then((x) => { setUser(x.username); setCanReview(x.can_review); })
      .catch(() => {})
      .finally(() => setChecking(false));
  }, []);
  useEffect(() => {
    setSearchDraft(filters.q);
  }, [filters.q]);
  useEffect(() => {
    if (!user) return;
    const query = new URLSearchParams(
      Object.entries(filters).filter(([, value]) => value && value !== "all"),
    );
    const dateTo = new Date();
    const dateFrom = new Date();

    dateFrom.setDate(dateTo.getDate() - (rangeDays - 1));

    query.set("date_from", dateFrom.toISOString().slice(0, 10));
    query.set("date_to", dateTo.toISOString().slice(0, 10));

    const optionQuery = new URLSearchParams();
    const callQuery = new URLSearchParams(query);
    if (filters.q) {
      query.delete("q");
      query.set("search", filters.q);
      query.set("search_type", "auto");
      callQuery.delete("q");
      callQuery.set("search", filters.q);
      callQuery.set("search_type", "auto");
    }
    if (filters.dialer !== "all") optionQuery.set("dialer", filters.dialer);
    if (filters.campaign !== "all")
      optionQuery.set("campaign", filters.campaign);
    setLoading(true);
    Promise.all([
      api<Dashboard>(`/api/v1/dashboard?${query}`),
      api<{ items: Call[] }>(`/api/v1/calls?limit=100&${callQuery}`),
      api<FilterOptions>(`/api/v1/dashboard/filter-options?${optionQuery}`),
    ])
      .then(([data, callData, filterData]) => {
        setDashboard(data);
        setCalls(callData.items);
        setOptions(filterData);
        setError("");
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Dashboard unavailable"),
      )
      .finally(() => setLoading(false));
  }, [user, filters, rangeDays, refreshKey]);
  if (checking) return <div className="app-loading">Loading...</div>;
  if (!user) return <Login done={(username, allowed) => { setUser(username); setCanReview(allowed); }} />;
  const summary = dashboard.summary;
  const reviewCount = Math.round((summary.total * summary.review_rate) / 100);
  return (
    <div className="app-shell">
      <Filters filters={filters} setFilters={setFilters} options={options} page={page} setPage={setPage} />
      <main className="main-content">
        <header className="topbar">
          <h1>{page === "overview" ? "Overview" : page === "evaluations" ? "Call evaluations" : page === "review" ? "Human review" : page === "regrade" ? "Timestamp regrading" : "Dialer intake"}</h1>
          <div className="topbar-meta">
            <span className="status-dot" />
            Pipeline operational
          </div>
        </header>
        {error && <div className="error-banner">{error}</div>}
        {page === "overview" && <>
        <section className="overview-hero">
          <span className="hero-glyph">Q</span>
          <h2>How is the call center performing?</h2>
          <p>Your dialer recordings are collected and evaluated automatically. Review recent results,<br /> investigate exceptions, and keep every score auditable.</p>
          <form className="overview-recording-search" onSubmit={(event) => {
            event.preventDefault();
            setFilters({ ...filters, q: searchDraft.trim() });
          }}>
            <label htmlFor="overview-recording-search">Search by Lead ID or Phone Number</label>
            <div>
              <input
                id="overview-recording-search"
                type="search"
                value={searchDraft}
                placeholder="Search by Lead ID or Phone Number"
                onChange={(event) => setSearchDraft(event.target.value)}
                aria-invalid={Boolean(error)}
              />
              <button className="primary" type="submit" disabled={loading || !searchDraft.trim()}>
                {loading ? "Searching…" : "Search"}
              </button>
              {(filters.q || searchDraft) && <button type="button" onClick={() => {
                setSearchDraft("");
                setFilters({ ...filters, q: "" });
              }}>Clear search</button>}
            </div>
            {filters.q && <small>{loading ? "Loading matching recordings…" : `${calls.length} matching recording${calls.length === 1 ? "" : "s"}`}</small>}
          </form>
        </section>
        <section className="metrics overview-metrics">
          <Metric
            label="Evaluated calls"
            value={summary.total.toLocaleString()}
            detail=""
          />
          <Metric
            label="Pass rate"
            value={`${summary.pass_rate}%`}
            detail=""
            tone="positive"
          />
          <Metric
            label="Needs review"
            value={reviewCount.toLocaleString()}
            detail=""
            tone="warning"
          />
          <Metric
            label="Recordings found"
            value={(summary.total + summary.hangup_count).toLocaleString()}
            detail=""
          />
        </section>
        <section className="calibration-section">
          <div className="analytics-heading"><div><h2>Dialer grading calibrations</h2></div></div>
          <div className="calibration-grid">
            {dashboard.calibrations.map((item) => (
              <article className="calibration-card" key={item.dialer}>
                <div><span className="status-dot" /><strong>{item.dialer}</strong></div>
                <h3>{item.program} calibration</h3>
                <p>{item.evaluated.toLocaleString()} real evaluated calls</p>
                <small>{item.passed} pass · {item.partial} partial · {item.failed} fail · {item.needs_review} review</small>
              </article>
            ))}
          </div>
        </section>
        <div className="analytics-heading">
          <div><h2>Performance analytics</h2></div>
          <div className="range-buttons">
        <button
           className={rangeDays === 7 ? "active" : ""}
            onClick={() => setRangeDays(7)}
        >
        7 days
        </button>

        <button
        className={rangeDays === 30 ? "active" : ""}
            onClick={() => setRangeDays(30)}
        >
        30 days
        </button>

        <button
            className={rangeDays === 90 ? "active" : ""}
            onClick={() => setRangeDays(90)}
        >
        90 days
        </button>
            </div>
        </div>
        <section className="charts">
          <Trend items={dashboard.over_time} />
          <Bars title="Results by client" items={dashboard.by_client} />
          <Bars title="Results by campaign" items={dashboard.by_campaign} />
          <Bars title="Results by dialer" items={dashboard.by_dialer} />
          <Bars title="Agent performance" items={dashboard.by_agent} />
          <Bars title="Team performance" items={dashboard.by_team} />
          <Bars title="Calibration usage" items={dashboard.by_calibration} />
          <Bars title="Disposition outcomes" items={dashboard.by_disposition} />
        </section>
        <Calls items={calls} onOpen={setSelected} />
        </>}
        {page === "evaluations" && <section className="subpage">
          <PageIntro title="Call evaluations" copy="Every transferred call imported from the dialer, with concise findings and source metadata." />
          <EvaluationRows items={calls} onOpen={setSelected} />
        </section>}
        {page === "review" && <section className="subpage">
          <PageIntro title="Human review" copy="Resolve only the calls where evidence or routing needs a person’s judgment." />
          <div className="pipeline-note">
            {calls.filter((x) => (x.final_result || x.overall_status) === "REVIEW_REQUIRED").length} calls are awaiting review. Open a call to inspect its transcript and mark it as pass or fail.
           </div>
          <EvaluationRows items={calls.filter((x) => (x.final_result || x.overall_status) === "REVIEW_REQUIRED")} onOpen={setSelected} />
        </section>}
        {page === "intake" && <IntakePage />}
        {page === "regrade" && <RegradePage />}
      </main>
      {selected && (
        <Drawer id={selected} canReview={canReview} onReviewed={() => setRefreshKey((value) => value + 1)} close={() => setSelected(null)} />
      )}
    </div>
  );
}

export default App;
