import TransferQa from "./TransferQa";
import FailedCalls from "./FailedCalls";
import ScoreReview from "./ScoreReview";
import RegradeHint from "./RegradeHint";
import { dashboardPresentation, filterPresentation } from "./dashboardPresentation";
import type { ReactNode } from "react";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, audioUrl, transcriptUrl } from "./api";
import DevelopmentPanel from "./DevelopmentPanel";
import DebouncedSearch from "./DebouncedSearch";
import TokenCosts from "./TokenCosts";
import WorkerPerformance from "./WorkerPerformance";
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
  AssistantResponse,
  AssistantSource,
} from "./types";

type Page = "overview" | "evaluations" | "review" | "performance" | "reports" | "analytics" | "calibrations" | "settings" | "intake" | "regrade" | "transfers" | "failed";
type AnalyticsTab = "insights" | "agents" | "campaigns" | "dispositions" | "progress";
type TrendRange = "daily" | "weekly" | "monthly";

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
  "vicidial_blue",
] as const;
const DIALER_LABELS: Record<string, string> = {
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
  date_from: "1969-01-01",
  date_to: "2100-01-01",
  q: "",
};
const emptyDashboard: Dashboard = {
  sample_data: false,
  summary: {
    total: 0, pass_rate: 0, fail_rate: 0, review_rate: 0,
    hangup_count: 0, hangup_rate: 0, average_score: null,
    average_audio_duration: null, recordings_found: 0,
    successfully_transferred_graded: 0, transfer_no_pickup: 0,
    hangup_on_transfer: 0, disposition_unresolved: 0, excluded_non_xfer: 0,
  },
  over_time: [], by_client: [], by_campaign: [], by_dialer: [], by_agent: [],
  by_team: [], by_calibration: [], by_disposition: [], calibrations: [],
  trends: [], scorecard: [],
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
  const icons: Record<string, string> = {
    "Evaluated calls": "✓", "Pass rate": "↗", "Needs review": "!",
    "Recordings found": "◉", "Average audio duration": "◷",
  };
  return (
    <article className={`metric-card ${tone}`}>
      <div className="metric-title"><span className="metric-icon" aria-hidden="true">{icons[label] || "◆"}</span><p>{label}</p></div>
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
const NAV_ITEMS = [
  ["overview", "⌂", "Overview"], ["evaluations", "◉", "Call evaluations"],
  ["review", "✓", "Human review"],
  ["failed", "!", "Failed Calls"],
  ["performance", "A", "Performance"],
  ["reports", "R", "Reports"], ["analytics", "↗", "Analytics"],
  ["calibrations", "◇", "Calibrations"],
  ["transfers", "⇄", "Transfer QA"],
  ["intake", "ϟ", "Dialer Intake"],
  ["settings", "⚙", "Settings"],
] as const;

function Sidebar({
  page,
  setPage,
  collapsed,
  setCollapsed,
  children,
}: {
  page: Page;
  setPage: (page: Page) => void;
  collapsed: boolean;
  setCollapsed: (value: boolean) => void;
  children?: ReactNode;
}) {
  return (
    <aside className={`sidebar nav-sidebar ${collapsed ? "collapsed" : ""}`}>
      <div className="brand-lockup sidebar-brand">
        <span className="brand-glyph">Q</span>
        <div>
          <b>AI QA</b>
          <small>COMMAND CENTER</small>
        </div>
      </div>
      <nav className="workspace-nav" aria-label="Workspace">
        {!collapsed && <p className="eyebrow">WORKSPACE</p>}
        {NAV_ITEMS.map(([key, icon, label]) => (
          <button key={key} title={label} aria-label={label} aria-current={page === key ? "page" : undefined} className={page === key ? "active" : ""} onClick={() => setPage(key as Page)}>
            <span className="nav-icon" aria-hidden="true">{icon}</span><span className="nav-label">{label}</span>
          </button>
        ))}
      </nav>
      {children}
      <div className="sidebar-foot">
        <button className="collapse-control" aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          <span aria-hidden="true">{collapsed ? "›" : "‹"}</span><span className="nav-label">Collapse</span>
        </button>
      </div>
    </aside>
  );
}

function formatDuration(seconds: number | null) {
  if (seconds == null) return "—";
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m ${Math.round(seconds % 60)}s`;
}

function TrendChart({ dashboard, range, setRange }: { dashboard: Dashboard; range: TrendRange; setRange: (range: TrendRange) => void }) {
  const buckets = new Map<string, { label: string; scoreSum: number; scoredCount: number; count: number; pass: number; review: number }>();
  const sourcePoints = dashboard.trends || dashboard.over_time.map((point) => ({
    ...point, average_score: dashboard.summary.average_score,
    pass_rate: dashboard.summary.pass_rate, review_rate: dashboard.summary.review_rate,
  }));
  sourcePoints.forEach((point) => {
    const date = new Date(`${point.label}T00:00:00`);
    let key = point.label;
    if (range === "weekly") {
      const monday = new Date(date); monday.setDate(date.getDate() - ((date.getDay() + 6) % 7)); key = monday.toISOString().slice(0, 10);
    } else if (range === "monthly") key = point.label.slice(0, 7);
    const bucket = buckets.get(key) || { label: key, scoreSum: 0, scoredCount: 0, count: 0, pass: 0, review: 0 };
    if (point.average_score != null) { bucket.scoreSum += point.average_score * point.count; bucket.scoredCount += point.count; }
    bucket.count += point.count; bucket.pass += point.pass_rate * point.count / 100; bucket.review += point.review_rate * point.count / 100;
    buckets.set(key, bucket);
  });
  const points = [...buckets.values()].map((item) => ({ ...item, score: item.scoredCount ? item.scoreSum / item.scoredCount : 0 })).slice(-16);
  const line = (metric: "score" | "pass" | "review") => points.flatMap((point, index) => {
    if (metric === "score" && !point.scoredCount) return [];
    const value = metric === "score" ? point.score : metric === "pass" ? point.pass / point.count * 100 : point.review / point.count * 100;
    return [`${points.length === 1 ? 50 : (index / (points.length - 1)) * 100},${100 - value}`];
  }).join(" ");
  const scoreLine = line("score"), passLine = line("pass"), reviewLine = line("review");
  return <section className="analytics-card trend-card">
    <div className="card-heading"><div><span className="section-kicker">QUALITY OVER TIME</span><h3>QA Score &amp; Review Trends</h3></div><div className="segmented">{(["daily", "weekly", "monthly"] as TrendRange[]).map((item) => <button className={range === item ? "active" : ""} onClick={() => setRange(item)} key={item}>{item}</button>)}</div></div>
    <div className="trend-summary"><div><span>Average Evaluation Score</span><strong>{dashboard.summary.average_score == null ? "—" : `${dashboard.summary.average_score}%`}</strong></div><div><span>Pass Rate</span><strong>{dashboard.summary.pass_rate}%</strong></div><div><span>Review Rate</span><strong>{dashboard.summary.review_rate}%</strong></div></div>
    <div className="line-chart" aria-label="Filtered QA score, pass rate, and review rate trends"><div className="chart-grid" />{points.length ? <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="QA score, pass rate and review rate, zero to one hundred percent"><polyline points={scoreLine} fill="none" stroke="#655cf6" strokeWidth="2.2" vectorEffect="non-scaling-stroke"/><polyline points={passLine} fill="none" stroke="#16a879" strokeWidth="1.7" vectorEffect="non-scaling-stroke"/><polyline points={reviewLine} fill="none" stroke="#f29a38" strokeWidth="1.7" vectorEffect="non-scaling-stroke"/></svg> : <div className="empty-chart">No scored evaluations match these filters.</div>}<div className="trend-legend"><span className="score">QA score</span><span className="pass">Pass rate</span><span className="review">Review rate</span></div><div className="chart-labels">{points.map((point) => <span key={point.label} title={point.label}>{range === "monthly" ? point.label : point.label.slice(5)}</span>)}</div></div>
  </section>;
}

function Scorecard({ items }: { items: Dashboard["scorecard"] }) {
  return <section className="analytics-card scorecard-card"><div className="card-heading"><div><span className="section-kicker">CALIBRATION RESULTS</span><h3>Scorecard Evaluation</h3></div><span className="count-pill">{items.length} questions</span></div><div className="scorecard-header"><span>Question</span><span>Weighted pass rate</span><span>Rated results</span></div><div className="scorecard-list">{items.slice(0, 12).map((item) => <div className="scorecard-row" key={item.criterion_id}><div title={item.question}><b>{item.question}</b><small>{item.criterion_id}</small></div><div className="score-progress" title="Passed plus half of partial results, divided by rated criterion results"><span><i style={{ width: `${item.percent}%` }} /></span><b>{item.percent}%</b></div><strong>{item.count}</strong></div>)}{!items.length && <div className="empty-chart">No calibration results match these filters.</div>}</div></section>;
}

function DispositionCard({ items }: { items: MetricPoint[] }) {
  const total = items.reduce((sum, item) => sum + item.count, 0);
  const colors = ["#665cf6", "#21a67a", "#f2a84b", "#e45d6d", "#4aa3df", "#9a78d2"];
  let cursor = 0;
  const gradient = items.slice(0, 6).map((item, index) => { const start = cursor; cursor += total ? item.count / total * 100 : 0; return `${colors[index]} ${start}% ${cursor}%`; }).join(", ");
  return <section className="analytics-card disposition-card"><div className="card-heading"><div><span className="section-kicker">CALL OUTCOMES</span><h3>Dispositions</h3></div><span className="count-pill">{total.toLocaleString()} calls</span></div><div className="donut-layout"><div className="donut" style={{ background: total ? `conic-gradient(${gradient})` : "#eef0f4" }}><span><strong>{total}</strong><small>Total</small></span></div><div className="legend">{items.slice(0, 6).map((item, index) => <div key={item.label}><i style={{ background: colors[index] }} /><span>{item.label.replaceAll("_", " ")}</span><b>{total ? Math.round(item.count / total * 100) : 0}%</b><small>{item.count}</small></div>)}</div></div></section>;
}

function TopFilters({ filters, setFilters, options }: { filters: Filters; setFilters: (f: Filters) => void; options: FilterOptions }) {
  const set = (key: keyof Filters, value: string) => setFilters({ ...filters, [key]: value });
  const selects: Array<[keyof Filters, string, string[]]> = [
    ["dialer", "Dialer", [...VALID_DIALERS]], ["campaign", "Campaign", options.campaigns.filter(value => value.replaceAll("_", " ").trim().replace(/\s+/g, " ").toLowerCase() !== "16600 va")],
    ["agent", "Agent", options.agents], ["team", "Team", options.teams],
    ["result", "Grade / Status", options.results], ["client", "Client", options.clients],
    ["raw_disposition", "Raw disposition", options.raw_dispositions],
    ["canonical_disposition", "Canonical disposition", options.canonical_dispositions],
    ["disposition_resolution_status", "Disposition resolution", options.disposition_resolution_statuses],
  ];
  const active = Object.entries(filters).filter(([key, value]) => value !== emptyFilters[key as keyof Filters]) as Array<[keyof Filters, string]>;
  const pretty = (value: string) => DIALER_LABELS[value] || value.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return <section className="filter-panel">
    <div className="filter-grid">
      {selects.map(([key, label, values]) => <label key={key}><span>{label}</span><select value={filters[key]} onChange={(e) => set(key, e.target.value)}><option value="all">All</option>{values.map((value) => <option key={value} value={value}>{pretty(value)}</option>)}</select></label>)}
      <label className="filter-search"><span>Lead ID / phone</span><DebouncedSearch value={filters.q} placeholder="Search records" onChange={value => set("q", value)} /></label>
      <label><span>Date from</span><input type="date" value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} /></label>
      <label><span>Date to</span><input type="date" value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} /></label>
    </div>
    <div className="applied-filters"><b>Applied Filters</b>{active.length ? active.map(([key, value]) => <button key={key} onClick={() => set(key, key === "q" || key.startsWith("date_") ? "" : "all")}>{pretty(value)} <span>×</span></button>) : <span>No filters applied</span>} {active.length > 1 && <button className="clear-filters" onClick={() => setFilters(emptyFilters)}>Clear all</button>}</div>
  </section>;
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
                  {call.agent_name || (call.agent_correlation_status === "PENDING" ? "Agent pending correlation" : "Unknown")}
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
                <td>{call.raw_disposition || call.transfer_status || "Unavailable"}</td>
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
      <span className="call-copy"><b>{call.lead_id ? `Lead ${call.lead_id}` : "Recorded call"} · {call.agent_name || (call.agent_correlation_status === "PENDING" ? "Agent pending correlation" : "Unknown agent")}</b><small>{call.non_gradable_reason_detail || call.review_reason || call.processing_error || call.non_gradable_reason || (call.overall_status ? `${call.overall_status.replaceAll("_", " ").toLowerCase()} evaluation with auditable transcript evidence.` : "Evaluation is processing or unavailable; no grade has been saved yet.")}</small><span className="call-tags"><i>Client: {call.client || "Unmapped"}</i><i>{call.vicidial_system || "Unknown dialer"}</i><i>{call.campaign_id || "Unknown campaign"}</i><i>{call.user_group || "Unassigned team"}</i></span></span>
      <Badge value={call.final_result || call.overall_status || "PROCESSING"} />
    </button>)}
    {!items.length && <div className="empty">No calls match the current filters.</div>}
  </div>;
}

function IntakePage() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [connectors, setConnectors] = useState<ConnectorHealth | null>(null);
  const [loadError, setLoadError] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState("");

  const load = async () => {
    try {
      const timestamp = Date.now();

      const [systemResult, healthResult] = await Promise.allSettled([
        api<SystemStatus>(`/api/v1/system/status?t=${timestamp}`),
        api<ConnectorHealth>(`/api/v1/connectors/health?t=${timestamp}`),
      ]);
      if (systemResult.status === "fulfilled") setStatus(systemResult.value);
      if (healthResult.status === "fulfilled") setConnectors(healthResult.value);
      if (systemResult.status === "rejected" && healthResult.status === "rejected") {
        throw healthResult.reason;
      }
      setLoadError(systemResult.status === "rejected" || healthResult.status === "rejected"
        ? "Some intake status information is temporarily unavailable."
        : "");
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
      const result = await api<{
        status?: string;
        summary?: { observed?: number; downloaded?: number; skipped?: number; failed?: number; connectors_failed?: number };
      }>("/api/v1/connectors/sync", {
        method: "POST",
        body: JSON.stringify({ limit: 5 }),
      });

      await load();

      if (result.status === "already_running") {
        setSyncMessage("A sync is already running. Refresh status shortly to see its results.");
      } else if (result.summary) {
        const summary = result.summary;
        const details = `${summary.observed || 0} recordings checked, ${summary.downloaded || 0} downloaded, ${summary.skipped || 0} skipped.`;
        if (summary.connectors_failed || summary.failed) {
          setLoadError(`Sync completed with errors: ${summary.connectors_failed || 0} connectors failed; ${summary.failed || 0} recordings failed. ${details}`);
        } else {
          setSyncMessage(`Sync complete. ${details}`);
        }
      } else {
        setLoadError("Sync returned no completion summary. Check connector health before retrying.");
      }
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
          {connectors?.manual_sync_allowed && <button onClick={syncNow} disabled={syncing}>
            {syncing ? "Syncing..." : "Sync now"}
          </button>}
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

      <div className="connector-status-grid">
        {Object.entries(connectors?.connectors || {}).map(([source, item]) => (
          <div className="metric-card" key={source}>
            <span>{source.replace(/^vicidial_/, "").toUpperCase()}</span>
            <strong>{item.database_status === "ok" ? "Connected" : "Unavailable"}</strong>
            <small>{item.last_successful_sync
              ? `Last sync ${new Date(item.last_successful_sync).toLocaleString()}`
              : item.error || "Waiting for synchronization status"}</small>
          </div>
        ))}
      </div>

      <section className="panel intake-recent">
        <h3>Recent transferred calls</h3>
        <div className="table-wrap"><table><thead><tr>
          <th>Time</th><th>Dialer</th><th>Lead</th><th>Agent</th>
          <th>Campaign</th><th>Client</th><th>Team</th><th>Status</th>
        </tr></thead><tbody>
          {(connectors?.recent_xfers || []).map((row) => <tr key={`${row.source}-${row.recording_id}-${row.ingestion_id}`}>
            <td>{row.call_started_at ? new Date(row.call_started_at).toLocaleString() : "Unavailable"}</td>
            <td>{row.source?.replace(/^vicidial_/, "").toUpperCase() || "Unknown"}</td>
            <td>{row.lead_id || "Unavailable"}</td>
            <td>{row.agent || (row.agent_correlation_status === "PENDING" ? "Pending correlation" : "Unknown")}</td>
            <td>{row.campaign || "Unavailable"}</td><td>{row.client || "Unmapped"}</td>
            <td>{row.team || "Unassigned"}</td><td><Badge value={row.disposition} /></td>
          </tr>)}
        </tbody></table></div>
        {!connectors?.recent_xfers?.length && <div className="empty">No recent eligible XFER recordings found.</div>}
      </section>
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

function formatSpeaker(value?: string | null) {
  const speaker = String(value || "").trim();
  if (!speaker || ["unknown", "none", "null"].includes(speaker.toLowerCase())) {
    return "Unknown speaker";
  }
  return speaker.replace(/^speaker\s+/i, "Speaker ");
}



type RegradeCapabilities = { writes_enabled: boolean; authentication_required?: boolean; runner_ready?: boolean; runner_suspended?: boolean; reason?: string };

function RegradePage() {
  const [job, setJob] = useState<RegradeJob>({ status: "not_started", counts: {} });
  const [capabilities, setCapabilities] = useState<RegradeCapabilities | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [message, setMessage] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [selection, setSelection] = useState<"all" | "count">("all");
  const [quantity, setQuantity] = useState("1");
  const [available, setAvailable] = useState<number | null>(null);
  const pending = useRef(false);
  const alive = useRef(false);
  const jobId = useRef<number | undefined>();
  const revision = useRef(0);
  const refreshStatus = async () => {
    const requestedRevision = revision.current;
    const suffix = jobId.current ? `?job_id=${jobId.current}` : "";
    const current = await api<RegradeJob>(`/api/v1/admin/regrade${suffix}`);
    if (alive.current && requestedRevision === revision.current) { setJob(current); jobId.current = current.job_id;
      if (typeof current.available_recordings === "number") setAvailable(current.available_recordings); }
  };
  useEffect(() => {
    alive.current = true;
    let cancelled = false;
    let timer: number;
    const load = async () => {
      if (pending.current) { timer = window.setTimeout(load, 3000); return; }
      try {
        await refreshStatus();
        if (!cancelled) setError("");
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Regrade status unavailable.");
      } finally {
        if (!cancelled) { setLoading(false); timer = window.setTimeout(load, 5000); }
      }
    };
    api<RegradeCapabilities>("/api/v1/admin/regrade/capabilities")
      .then((value) => { if (!cancelled) setCapabilities(value); })
      .catch(() => { if (!cancelled) setCapabilities({ writes_enabled: false, reason: "This server does not expose regrading permissions. Controls remain unavailable until the server supports regrading." }); });
    void load();
    return () => { cancelled = true; alive.current = false; window.clearTimeout(timer); };
  }, []);
  const count = (name: string) => Number(job.counts?.[name] || 0);
  const active = ["running", "paused"].includes(job.status);
  const resumable = job.status === "paused" || (job.status === "running" && job.runner_suspended === true);
  const requestedCount = selection === "all" ? available : Number(quantity);
  const quantityError = available === null ? "Refresh status to load the current available count."
    : available === 0 ? "No calls are currently available. Calls reserved by active jobs are excluded."
    : selection === "count" && (!quantity.trim() || !Number.isInteger(Number(quantity)) || Number(quantity) < 1 || Number(quantity) > available)
      ? `Enter a whole number from 1 to ${available.toLocaleString()}. The count cannot be below 1 or above the available calls.` : "";
  const writable = capabilities?.writes_enabled === true && !loading && !error && !busy;
  const canRun = writable && capabilities?.runner_ready !== false;
  const unavailable = !capabilities ? "Checking regrading permissions."
    : capabilities.authentication_required ? "Sign in with your QA reviewer account to enable this control."
    : !capabilities.writes_enabled ? capabilities.reason || "Reviewer permission is required."
    : loading ? "Wait for the status refresh to finish."
    : error ? "Refresh status to load a current job before using this control."
    : busy ? "Wait for the current request to finish." : "";
  const runnerUnavailable = unavailable || (capabilities?.runner_ready === false ? "The regrade runner is not ready. Refresh status shortly." : "");
  const tip = (description: string, reason = "") => reason ? `${description} Currently unavailable: ${reason}` : description;

  async function run(value: "sample" | "full" | "pause" | "resume" | "retry_failed" | "stop") {
    if (!writable || pending.current) return;
    if ((value === "sample" || value === "full") && quantityError) { setActionError(quantityError); return; }
    if (["pause", "resume", "retry_failed", "stop"].includes(value) && !job.job_id) return;
    pending.current = true;
    revision.current += 1;
    setBusy(value); setActionError(""); setMessage("");
    try {
      if (value === "sample" || value === "full") {
        const result = await api<RegradeJob>("/api/v1/admin/regrade", {
          method: "POST", body: JSON.stringify({ batch_size: 10, sample: value === "sample", max_recordings: selection === "count" ? Number(quantity) : undefined }),
        });
        if (!alive.current) return;
        jobId.current = result.job_id;
        setJob({ ...result, counts: result.counts || {} });
        setMessage(result.already_running ? "An existing regrade job is already active. Its current status is shown below." : result.eligible_recordings === 0 ? "No eligible calls remain for this grading version." : value === "sample" ? "Representative sample queued for processing." : "Full eligible regrade queued for processing.");
      } else {
        await api(`/api/v1/admin/regrade/${job.job_id}/action`, { method: "POST", body: JSON.stringify({ action: value }) });
        if (!alive.current) return;
        setMessage(value === "stop" ? "Regrade stopped. Remaining work was cancelled and saved results were kept. A call already processing may finish." : value === "pause" ? "Regrade paused. Any call already processing may finish." : value === "resume" ? "Regrade resumed." : "Failed calls queued for retry.");
      }
      await refreshStatus();
    } catch (err) {
      if (alive.current) setActionError(err instanceof Error ? err.message : "The regrade action failed. Try again.");
    } finally {
      pending.current = false;
      if (alive.current) setBusy("");
    }
  }
  async function refresh() {
    if (pending.current) return;
    setLoading(true); setActionError("");
    try { await refreshStatus(); setCapabilities(await api<RegradeCapabilities>("/api/v1/admin/regrade/capabilities")); setError(""); }
    catch (err) { setError(err instanceof Error ? err.message : "Regrade status unavailable."); }
    finally { if (alive.current) setLoading(false); }
  }
  async function signIn(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    pending.current = true; setBusy("signin"); setActionError("");
    try {
      await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
      const available = await api<RegradeCapabilities>("/api/v1/admin/regrade/capabilities");
      if (!alive.current) return;
      setCapabilities(available); setPassword("");
      setMessage(available.writes_enabled ? "Signed in. Regrading controls are ready." : available.reason || "Reviewer permission is required.");
      await refreshStatus();
    } catch (err) {
      if (alive.current) setActionError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      pending.current = false;
      if (alive.current) setBusy("");
    }
  }
  return <section className="subpage">
    <PageIntro title="Timestamp evidence regrading" copy="Regrade XFER calls using stored timestamp evidence and preserved audit history." />
    {capabilities && !capabilities.writes_enabled && <div className="pipeline-note" role="status"><b>{capabilities.authentication_required ? "Sign in to use regrading." : "Regrading controls unavailable."}</b> {capabilities.reason || "The dashboard is read-only. Regrading controls require a writable regrade service and a running worker."}</div>}
    {capabilities?.authentication_required && <form className="panel" onSubmit={(event) => void signIn(event)}>
      <h3>QA reviewer sign-in</h3>
      <label>Username<input name="username" title="Your existing QA reviewer username." autoComplete="username" value={username} disabled={!!busy} onChange={(event) => setUsername(event.target.value)} /></label>
      <label>Password<input name="password" title="Your QA dashboard password. Signing in enables authorized regrade actions." type="password" autoComplete="current-password" value={password} disabled={!!busy} onChange={(event) => setPassword(event.target.value)} /></label>
      <button type="submit" disabled={!!busy || !username.trim() || !password}>{busy === "signin" ? "Signing in…" : "Sign in"}</button>
    </form>}
    {!capabilities && <p role="status">Checking regrading availability…</p>}
    {capabilities?.runner_ready && <p role="status">{job.runner_suspended ? "Existing work is suspended. Use Resume to continue it or Stop to cancel the remaining work." : "Regrade runner ready. Jobs started here will be processed automatically."}</p>}
    <div className="summary-grid" aria-busy={loading}>
      <RegradeHint metric label="Eligible" text="Calls selected for the displayed job, out of all evaluated calls recorded when it was created. This is not a fresh eligibility preview."><Metric label="Eligible" value={loading && !job.job_id ? "—" : String(job.eligible_recordings || 0)} detail={`of ${job.total_recordings || 0} recordings`} /></RegradeHint>
      <RegradeHint metric label="Progress" text="Percentage of job items finished, including completed, skipped, failed, and review-required calls. 100% does not mean every call passed QA."><Metric label="Progress" value={`${job.progress_percentage || 0}%`} detail={job.status.replaceAll("_", " ")} /></RegradeHint>
      <RegradeHint metric label="Completed" text="Calls successfully regraded. This is processing completion, not the number of QA PASS results. Calls needing human review are counted separately."><Metric label="Completed" value={String(count("completed"))} detail={`${count("review_required")} review required`} /></RegradeHint>
      <RegradeHint metric end label="Failed" text="Calls whose regrade attempt failed. Queued calls are waiting; processing calls are currently being worked on. Retry failed queues failed attempts again."><Metric label="Failed" value={String(count("failed"))} detail={`${count("queued")} queued · ${count("processing")} processing`} /></RegradeHint>
    </div>
    <section className="panel">
      <div className="connector-heading"><h3>Regrade controls</h3><RegradeHint label="Refresh status" end text="Read the latest counts, job status, permissions, and runner availability. This does not start or restart a regrade. The page also checks job progress automatically."><button onClick={() => void refresh()} disabled={loading || !!busy}>{loading ? "Refreshing…" : "Refresh status"}</button></RegradeHint></div>
      <p>Run and validate a representative sample before starting the complete eligible population.</p>
      {job.job_id && <p>Job #{job.job_id} · {job.status.replaceAll("_", " ")}</p>}
      <div className="regrade-count-fields">
        <label>Available to regrade<input aria-label="Available to regrade" value={available === null ? "Loading…" : available.toLocaleString()} readOnly aria-describedby="regrade-count-help" /></label>
        <label>How many to regrade<select aria-label="How many to regrade" value={selection} disabled={!!busy || active} onChange={(event) => setSelection(event.target.value as "all" | "count")}>
          <option value="all">All available</option><option value="count">Choose a number</option>
        </select></label>
        <RegradeHint label="Number to regrade" end text="Choose All available to use the complete available pool, or Choose a number to enter a limit. The number must be a whole number from 1 through the currently available count. The server checks the limit again when you start.">
          <label>Number to regrade<input aria-label="Number to regrade" type="number" min={1} max={available ?? undefined} step={1} inputMode="numeric"
            value={selection === "all" ? available ?? "" : quantity} readOnly={selection === "all"} disabled={!!busy || active || available === null || available === 0}
            aria-invalid={selection === "count" && !!quantityError} aria-describedby="regrade-count-help"
            onChange={(event) => setQuantity(event.target.value)} /></label>
        </RegradeHint>
      </div>
      <p id="regrade-count-help" role="status">{quantityError || `Valid range: 1–${available?.toLocaleString()} calls. ${requestedCount?.toLocaleString()} selected. Availability is checked again when the job starts.`}</p>
      {count("cancelled") > 0 && <p>{count("cancelled").toLocaleString()} calls cancelled. Saved regrade results are retained.</p>}

      <div className="review-actions" aria-busy={!!busy}>
        <RegradeHint label="Start sample" text={tip("Queue a representative sample of up to 12 eligible XFER calls within your selected count, across calibrations and previous results. Use it to check grading before a full run.", runnerUnavailable || (active ? "A job is already running or paused. Finish or stop it before starting another." : quantityError))}><button className="primary" disabled={!canRun || active || !!quantityError} onClick={() => void run("sample")}>{busy === "sample" ? "Starting sample…" : "Start sample"}</button></RegradeHint>
        <RegradeHint label="Pause" text={tip("Stop taking new calls from this job. A call already processing may finish; queued work is kept for Resume.", unavailable || (!job.job_id ? "There is no job to pause." : job.status !== "running" ? "Pause is available only while a job is running." : ""))}><button disabled={!writable || !job.job_id || job.status !== "running"} onClick={() => void run("pause")}>{busy === "pause" ? "Pausing…" : "Pause"}</button></RegradeHint>
        <RegradeHint label="Stop" text={tip("Stop this job and cancel its remaining queued calls. Saved grades and audit history are kept. A call already processing may finish. A stopped job cannot be resumed; start a new job to regrade remaining calls.", unavailable || (!job.job_id || !active ? "There is no running or paused job to stop." : ""))}><button className="regrade-stop" disabled={!writable || !job.job_id || !active} onClick={() => void run("stop")}>{busy === "stop" ? "Stopping…" : "Stop"}</button></RegradeHint>
        <RegradeHint label="Resume" text={tip("Continue the same paused job from its remaining queue, without creating a new job.", runnerUnavailable || (!job.job_id ? "There is no job to resume." : !resumable ? "Resume is available only for paused or suspended work." : ""))}><button disabled={!canRun || !job.job_id || !resumable} onClick={() => void run("resume")}>{busy === "resume" ? "Resuming…" : "Resume"}</button></RegradeHint>
        <RegradeHint label="Retry failed" text={tip("Queue only failed calls in this job for another attempt. Completed calls are not queued again.", runnerUnavailable || (!job.job_id ? "There is no job to retry." : job.status === "stopped" ? "Stopped jobs cannot be retried. Start a new job instead." : !count("failed") ? "This job has no failed calls." : job.status === "running" ? "Pause the job before retrying failed calls." : ""))}><button disabled={!canRun || !job.job_id || !count("failed") || job.status === "running" || job.status === "stopped"} onClick={() => void run("retry_failed")}>{busy === "retry_failed" ? "Queueing retries…" : "Retry failed"}</button></RegradeHint>
        <RegradeHint end label="Start full regrade" text={tip("Queue your selected number of eligible XFER calls not yet graded with this grading version. Choose All available to run the complete pool. Calls are processed automatically using the configured grading provider, and previous grades remain in audit history. Grading uses API credits.", runnerUnavailable || (active ? "A job is already running or paused. Finish or stop it before starting another." : quantityError))}><button disabled={!canRun || active || !!quantityError} onClick={() => void run("full")}>{busy === "full" ? "Starting regrade…" : "Start full regrade"}</button></RegradeHint>
      </div>
      {(job.runner_error || (capabilities?.writes_enabled && capabilities.runner_ready === false)) && <p className="form-error" role="alert">{job.runner_error || capabilities?.reason || "The regrade runner is not ready. Refresh status shortly."}</p>}
      {(error || actionError) && <p className="form-error" role="alert">{error || actionError}</p>}
      {message && <p className="success-text" role="status">{message}</p>}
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
    [loadError, setLoadError] = useState(""),
    [segments, setSegments] = useState<TranscriptSegment[]>([]),
    [reviewerName, setReviewerName] = useState(""),
    [notes, setNotes] = useState(""),
    [message, setMessage] = useState(""),
    [reviewError, setReviewError] = useState(false),
    [savingReview, setSavingReview] = useState(false),
    [audioError, setAudioError] = useState("");
  const audioPlayers = useRef<Record<number, HTMLAudioElement | null>>({});
  const pendingSeek = useRef<{ player: HTMLAudioElement; listener: () => void } | null>(null);
  const evidencePanel = useRef<HTMLElement | null>(null);
  function inspectEvidence() {
    const panel = evidencePanel.current;
    if (!panel) return;
    panel.focus({ preventScroll: true });
    panel.scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "start",
    });
  }
  function seekEvidence(evidence: any) {
    const id = Number(evidence.ingestion_id || (item?.recordings?.length === 1 ? item.recordings[0].ingestion_id : 0));
    const player = audioPlayers.current[id];
    if (!player) { setAudioError("The recording for this evidence is unavailable. Select an available recording below."); return; }
    const seconds = Number(evidence.seek_seconds ?? evidence.start_seconds ?? 0);
    if (!Number.isFinite(seconds) || seconds < 0) { setAudioError("This evidence has an invalid audio timestamp."); return; }
    setAudioError("");
    if (pendingSeek.current) pendingSeek.current.player.removeEventListener("loadedmetadata", pendingSeek.current.listener);
    Object.values(audioPlayers.current).forEach(other => { if (other && other !== player) other.pause(); });
    const seek = () => {
      pendingSeek.current = null;
      try { player.currentTime = Number.isFinite(player.duration) ? Math.min(seconds, player.duration) : seconds; }
      catch { setAudioError("Unable to seek this recording. Reload audio and try again."); }
    };
    if (player.readyState >= 1) seek();
    else {
      pendingSeek.current = { player, listener: seek };
      player.addEventListener("loadedmetadata", seek, { once: true });
      player.load();
    }
    void player.play().catch(() => setAudioError("Playback could not start. Press Play on the recording, or reload audio and try again."));
    player.scrollIntoView({ block: "nearest" });
  }
  useEffect(() => {
    const controller = new AbortController();
    setItem(null); setSegments([]); setLoadError(""); setAudioError("");
    api<Evaluation>(`/api/v1/evaluations/${id}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setItem(value); })
      .catch(reason => { if (!controller.signal.aborted) setLoadError(reason instanceof Error ? reason.message : "Evaluation unavailable"); });
    api<{ items: TranscriptSegment[] }>(`/api/v1/evaluations/${id}/segments`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setSegments(value.items.filter(segment => String(segment.text || segment.content || segment.utterance || "").trim())); })
      .catch(() => {});
    return () => {
      controller.abort();
      if (pendingSeek.current) {
        pendingSeek.current.player.removeEventListener("loadedmetadata", pendingSeek.current.listener);
        pendingSeek.current = null;
      }
    };
  }, [id]);
  async function review(decision: "PASS" | "FAIL") {
    const enteredReviewer = reviewerName.trim();
    const reason = notes.trim();
    if (enteredReviewer.length < 2) {
      setReviewError(true);
      setMessage("Enter your name or initials before saving.");
      return;
    }
    if (reason.length < 3) {
      setReviewError(true);
      setMessage("Enter a short review reason before saving.");
      return;
    }
    if (!window.confirm(`Confirm manual ${decision} decision?`)) return;
    setSavingReview(true);
    setMessage("");
    setReviewError(false);
    try {
      await api(`/api/v1/evaluations/${id}/review`, {
        method: "POST",
        body: JSON.stringify({ decision, reason, reviewer_name: enteredReviewer }),
      });
      const refreshed = await api<Evaluation>(`/api/v1/evaluations/${id}`);
      setItem(refreshed);
      setNotes("");
      setReviewerName("");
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
          <div className="loading" role="status">{loadError || "Loading evaluation..."}</div>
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
            <div className="review-actions">
              <button type="button" className="secondary" aria-controls={`evaluation-evidence-${id}`} onClick={inspectEvidence}>Inspect Evidence</button>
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
            <section className="panel">
              <p className="eyebrow">TIMESTAMPED TRANSCRIPT</p>

              {segments.length ? (
                <div className="timestamped-transcript">
                  {segments.map((segment, index) => (
                    <div className="transcript-row" key={index}>
                      <span className="transcript-time">
                        [{formatTimestamp(segment.start_seconds)}]
                      </span>
                      <b className="transcript-speaker">
                        {formatSpeaker(segment.speaker_label || segment.speaker_role || segment.speaker_id)}
                      </b>
                      <span className="transcript-text">{segment.text || segment.content || segment.utterance}</span>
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
            <section className="panel" id={`evaluation-evidence-${id}`} ref={evidencePanel} tabIndex={-1} role="region" aria-labelledby={`evaluation-evidence-heading-${id}`}>
              <h3 className="eyebrow" id={`evaluation-evidence-heading-${id}`}>CRITERIA & EVIDENCE</h3>
              {item.recordings?.length ? item.recordings.map((recording, index) => (
                <div key={recording.ingestion_id}>
                  <p>Recording {index + 1}</p>
                  <audio
                    ref={(node) => { audioPlayers.current[recording.ingestion_id] = node; }}
                    controls preload="metadata" aria-label={`Evidence recording ${index + 1}`}
                    src={audioUrl(recording.ingestion_id, recording.playback_token)}
                    onError={() => setAudioError("Audio could not be loaded or decoded. Reload audio to retry; if it still fails, the recording may be unavailable or unsupported.")}
                    onPlaying={() => setAudioError("")}
                  />
                </div>
              )) : <p>No audio recording is available for this evaluation.</p>}
              {audioError && <div role="alert"><p>{audioError}</p><button type="button" onClick={() => {
                setAudioError("");
                Object.values(audioPlayers.current).forEach(player => player?.load());
              }}>Reload audio</button></div>}
              <p className="evidence-readonly-note">Automated criteria and quoted evidence are read-only. To change the overall score, use the score evaluation below and select <b>Save revised score</b>.</p>
              <a href={`#score-evaluation-${id}`}>Go to score evaluation</a>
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
                    {Array.isArray(criterion.evidence) && criterion.evidence.length ? criterion.evidence.map((evidence: any, evidenceIndex: number) => (
                      <div className="evidence-row" key={`${evidence.timestamp}-${evidenceIndex}`}>
                        <button className="timestamp-link" onClick={() => seekEvidence(evidence)}>{evidence.timestamp}</button>
                        <span><b>{evidence.speaker || "Unknown Speaker"}</b> — “{evidence.excerpt}”</span>
                      </div>
                    )) : <p>{criterion.evidence_type === "ABSENCE" ? (criterion.reason || "Required statement was not found in the complete transcript.") : "No validated timestamped evidence recorded."}</p>}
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
            {(canReview && !item.reviewed && item.decision_source !== "manual" && (
              item.review_required === true ||
              ["true", "1", "yes"].includes(String(item.review_required).toLowerCase()) ||
              item.review_status === "needs_review" ||
              (item.final_result || item.overall_status) === "REVIEW_REQUIRED"
            )) && (
              <section className="panel review-controls-panel">
                <p className="eyebrow">REVIEW CONTROLS</p>
                <p>Make an authorized final decision. The automated score and result remain unchanged for audit.</p>
                <label htmlFor="manual-reviewer-name">Reviewer name or initials</label>
                <input
                  id="manual-reviewer-name"
                  value={reviewerName}
                  disabled={savingReview}
                  placeholder="Entered identity (not verified)"
                  onChange={(e) => setReviewerName(e.target.value)}
                />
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
                  <button className="manual-pass" disabled={savingReview || reviewerName.trim().length < 2 || notes.trim().length < 3} onClick={() => review("PASS")}>
                    {savingReview ? "Saving…" : "Mark as Pass"}
                  </button>
                  <button className="manual-fail" disabled={savingReview || reviewerName.trim().length < 2 || notes.trim().length < 3} onClick={() => review("FAIL")}>
                    {savingReview ? "Saving…" : "Mark as Fail"}
                  </button>
                </div>
              </section>
            )}
            {message && <p className={reviewError ? "form-error" : "success-text"}>{message}</p>}
            <ScoreReview key={id} evaluationId={id} onSaved={() => {
              api<Evaluation>(`/api/v1/evaluations/${id}`).then(setItem).catch(() => {});
              onReviewed();
            }} />
          </>
        )}
      </aside>
    </div>
  );
}
type ChatMessage = { role: "user" | "assistant"; content: string; sources?: AssistantSource[] };
const QUICK_PROMPTS = [
  "Summarize current QA performance",
  "Show top failing scorecard questions",
  "Which agents need the most review?",
  "Explain the current pass rate",
  "Compare dialers",
];

function QaAssistant({ filters, page, evaluationId, onOpenEvaluation }: {
  filters: Filters; page: Page; evaluationId: number | null;
  onOpenEvaluation: (id: number) => void;
}) {
  const [open, setOpen] = useState(false), [input, setInput] = useState(""),
    [loading, setLoading] = useState(false), [error, setError] = useState(""),
    [conversationId, setConversationId] = useState<string | null>(null),
    [messages, setMessages] = useState<ChatMessage[]>([]);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), [messages, loading]);
  async function send(question = input) {
    const clean = question.trim();
    if (!clean || loading) return;
    const prior = messages.slice(-8).map(({ role, content }) => ({ role, content }));
    setMessages((items) => [...items, { role: "user", content: clean }]);
    setInput(""); setError(""); setLoading(true);
    try {
      const result = await api<AssistantResponse>("/api/v1/assistant/chat", {
        method: "POST",
        body: JSON.stringify({
          question: clean, conversation_id: conversationId, history: prior,
          context: { ...filters, page, evaluation_id: evaluationId },
        }),
      });
      setConversationId(result.conversation_id);
      setMessages((items) => [...items, { role: "assistant", content: result.answer, sources: result.sources }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The assistant is unavailable.");
    } finally { setLoading(false); }
  }
  function clear() { setMessages([]); setConversationId(null); setError(""); }
  const mode = evaluationId ? "Evaluation Assistant" : page === "overview" || page === "analytics" ? "Dashboard Assistant" : "QA Assistant";
  return <div className={`qa-assistant ${open ? "open" : ""}`}>
    {open ? <section className="assistant-panel" role="dialog" aria-label="QA Assistant">
      <header><span className="assistant-mark">✦</span><div><b>QA Assistant</b><small>{mode} · Read-only</small></div><button onClick={() => setOpen(false)} aria-label="Minimize assistant">—</button><button onClick={() => setOpen(false)} aria-label="Close assistant">×</button></header>
      <div className="assistant-messages">
        {!messages.length && <div className="assistant-welcome"><span>✦</span><h3>How can I help?</h3><p>I’ll use the current dashboard filters and only approved read-only data.</p><div>{QUICK_PROMPTS.map((prompt) => <button key={prompt} onClick={() => send(prompt)}>{prompt}</button>)}</div></div>}
        {messages.map((message, index) => <article className={`assistant-message ${message.role}`} key={`${message.role}-${index}`}><p>{message.content}</p>{message.sources?.length ? <footer>{message.sources.map((source, sourceIndex) => source.evaluation_id ? <button key={sourceIndex} onClick={() => onOpenEvaluation(source.evaluation_id!)}>Open evaluation {source.evaluation_id}</button> : <span key={sourceIndex}>{source.calls_analyzed ?? 0} records · {source.dialer && source.dialer !== "all" ? source.dialer : "current filters"}</span>)}</footer> : null}</article>)}
        {loading && <div className="assistant-loading"><i/><i/><i/><span>Analyzing approved QA data…</span></div>}
        {error && <div className="assistant-error">{error}</div>}<div ref={endRef}/>
      </div>
      <form onSubmit={(event) => { event.preventDefault(); send(); }}><textarea aria-label="Ask QA Assistant" value={input} onChange={(e) => setInput(e.target.value)} placeholder={evaluationId ? "Ask about this evaluation…" : "Ask about QA performance…"} rows={2}/><button type="submit" disabled={loading || !input.trim()} aria-label="Send message">➤</button></form>
      <button className="assistant-clear" onClick={clear} disabled={!messages.length}>Clear conversation</button>
    </section> : <button className="assistant-bubble" onClick={() => setOpen(true)} aria-label="Open QA Assistant"><span>✦</span><i>QA</i></button>}
  </div>;
}

function App() {
  const callsPreviewRef = useRef<HTMLDivElement>(null);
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
    [callsState, setCallsState] = useState<"idle" | "loading" | "ready" | "error">("idle"),
    [overviewCallsVisible, setOverviewCallsVisible] = useState(false),
    [page, setCurrentPage] = useState<Page>("overview"),
    [selected, setSelected] = useState<number | null>(null),
    [loading, setLoading] = useState(false),
    [refreshKey, setRefreshKey] = useState(0),
    [filtersOpen, setFiltersOpen] = useState(true),
    [sidebarCollapsed, setSidebarCollapsed] = useState(() => localStorage.getItem("qa-sidebar-collapsed") === "true"),
    [analyticsTab, setAnalyticsTab] = useState<AnalyticsTab>("insights"),
    [trendRange, setTrendRange] = useState<TrendRange>("daily"),
    [loadErrors, setLoadErrors] = useState<Record<string,string>>({});
  function setPage(nextPage: Page) {
    if (nextPage !== page) setSelected(null);
    setCurrentPage(nextPage);
  }
  const needsDashboard = ["overview", "performance", "analytics", "calibrations"].includes(page);
  const needsCalls = ["evaluations", "review", "reports"].includes(page) || (page === "overview" && overviewCallsVisible);
  const optionDialer = filters.dialer, optionCampaign = filters.campaign;
  const needsFilterOptions = page === "overview" && filtersOpen;
  const error = [needsDashboard ? loadErrors.dashboard : "", needsCalls ? loadErrors.calls : "", needsFilterOptions ? loadErrors.filters : ""].filter(Boolean).join(" ");
  useEffect(() => localStorage.setItem("qa-sidebar-collapsed", String(sidebarCollapsed)), [sidebarCollapsed]);
  useEffect(() => {
    if (page !== "overview") { setOverviewCallsVisible(false); return; }
    if (!user || checking || !callsPreviewRef.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { setOverviewCallsVisible(true); observer.disconnect(); }
    }, { rootMargin: "200px" });
    observer.observe(callsPreviewRef.current);
    return () => observer.disconnect();
  }, [page, user, checking]);
  useEffect(() => {
    api<{ username: string; can_review: boolean }>("/api/v1/auth/me")
      .then((x) => { setUser(x.username); setCanReview(x.can_review); })
      .catch(() => {})
      .finally(() => setChecking(false));
  }, []);
  useEffect(() => {
    if (!user || !needsDashboard) return;
    const controller = new AbortController();
    const query = new URLSearchParams(Object.entries(filters).filter(([,value]) => value && value !== "all"));
    if (filters.q) { query.delete("q"); query.set("search", filters.q); query.set("search_type", "auto"); }
    setLoading(true);
    api<Dashboard>(`/api/v1/dashboard?${query}`, {signal:controller.signal})
      .then(data => { if (!controller.signal.aborted) {setDashboard(dashboardPresentation(data));setLoadErrors(previous=>({...previous,dashboard:""}));} })
      .catch(reason => { if (!controller.signal.aborted) setLoadErrors(previous=>({...previous,dashboard:reason instanceof Error?reason.message:"Dashboard unavailable"})); })
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  }, [user,filters,refreshKey,needsDashboard]);
  useEffect(() => {
    if (!user || !needsCalls) return;
    const controller = new AbortController();
    setCallsState("loading");
    const query = new URLSearchParams(Object.entries(filters).filter(([,value]) => value && value !== "all"));
    if(filters.q){query.delete("q");query.set("search",filters.q);query.set("search_type","auto");}
    api<{items:Call[]}>(`/api/v1/calls?limit=100&${query}`,{signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted){setCalls(data.items);setCallsState("ready");setLoadErrors(previous=>({...previous,calls:""}));}})
      .catch(reason=>{if(!controller.signal.aborted){setCallsState("error");setLoadErrors(previous=>({...previous,calls:reason instanceof Error?reason.message:"Calls unavailable"}));}});
    return ()=>controller.abort();
  },[user,filters,refreshKey,needsCalls]);
  useEffect(()=>{
    if(!user || !needsFilterOptions)return;
    const controller=new AbortController();const query=new URLSearchParams();
    if(optionDialer!=="all")query.set("dialer",optionDialer);
    if(optionCampaign!=="all")query.set("campaign",optionCampaign);
    api<FilterOptions>(`/api/v1/dashboard/filter-options?${query}`,{signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted){setOptions(filterPresentation(data));setLoadErrors(previous=>({...previous,filters:""}));}})
      .catch(reason=>{if(!controller.signal.aborted)setLoadErrors(previous=>({...previous,filters:reason instanceof Error?reason.message:"Filters unavailable"}));});
    return ()=>controller.abort();
  },[user,optionDialer,optionCampaign,refreshKey,needsFilterOptions]);
  if (checking) return <div className="app-loading">Loading...</div>;
  if (!user) return <Login done={(username, allowed) => { setUser(username); setCanReview(allowed); }} />;
  const summary = dashboard.summary;
  const activeFilterCount = (Object.keys(filters) as Array<keyof Filters>).filter(key => filters[key] !== emptyFilters[key]).length;
  const pageTitle = NAV_ITEMS.find(([key]) => key === page)?.[2] || (page === "intake" ? "Dialer Intake" : "Timestamp Regrading");
  return (
    <div className={`app-shell oct14-restoration ${sidebarCollapsed ? "sidebar-is-collapsed" : ""}`}>
      <Sidebar page={page} setPage={setPage} collapsed={sidebarCollapsed} setCollapsed={setSidebarCollapsed}>
        {page === "overview" && <details className="sidebar-filters dashboard-filter-panel" open={filtersOpen} onToggle={event => setFiltersOpen(event.currentTarget.open)}>
          <summary>FILTERS{activeFilterCount ? ` · ${activeFilterCount} active` : ""}</summary>
          <TopFilters filters={filters} setFilters={setFilters} options={options} />
        </details>}
      </Sidebar>
      <main className="main-content">
        <header className="topbar">
          <div><span className="topbar-kicker">AI QA COMMAND CENTER</span><h1>{page === "overview" ? "Overview" : pageTitle}</h1></div>
          <div className="topbar-meta">
            <span className="status-dot" />
            Dashboard online
          </div>
        </header>
        {error && <div className="error-banner">{error}</div>}
        {page === "overview" && <>
            <div className="development-mode-host"><DevelopmentPanel /></div>

        <section className="dashboard-intro overview-hero">
          <div className="welcome-content"><span className="welcome-glyph hero-glyph" aria-hidden="true">Q</span><h2>How is the call center performing?</h2><p>Your dialer recordings are collected and evaluated automatically. Review recent results, investigate exceptions, and keep every score auditable.</p></div>
          <div className="overview-search report-search"><label><span className="sr-only">Search records by lead ID or phone</span><DebouncedSearch placeholder="Search lead ID or phone…" value={filters.q} onChange={q => setFilters({ ...filters, q })} /></label><button onClick={() => setPage("evaluations")}>View all</button></div>
          <button className="refresh-button" onClick={() => setRefreshKey((value) => value + 1)} disabled={loading}>{loading ? "Refreshing…" : "↻ Refresh data"}</button>
        </section>
        <p className="metrics-scope">{filters.dialer === "all" ? "All dialers" : DIALER_LABELS[filters.dialer] || filters.dialer} · {activeFilterCount ? "Filtered results" : "All available records"}</p>
        <section className="metrics overview-metrics summary-metrics">
          <Metric
            label="Evaluated calls"
            value={summary.total.toLocaleString()}
            detail=""
            tone="blue"
          />
          <Metric
            label="Pass rate"
            value={`${summary.pass_rate}%`}
            detail=""
            tone="positive"
          />
          <Metric
            label="Review rate"
            value={`${summary.review_rate}%`}
            detail=""
            tone="warning"
          />
          <Metric
            label="Recordings found"
            value={(summary.recordings_found ?? summary.total).toLocaleString()}
            detail=""
            tone="purple"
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
        <div className="analytics-heading historical-heading"><h2>Performance analytics</h2><div className="range-buttons">{[7, 30, 90].map(days => {
          const end = new Date(), start = new Date(); start.setDate(end.getDate() - (days - 1));
          const date_from = start.toISOString().slice(0, 10), date_to = end.toISOString().slice(0, 10);
          return <button type="button" key={days} className={filters.date_from === date_from && filters.date_to === date_to ? "active" : ""} onClick={() => setFilters({ ...filters, date_from, date_to })}>{days} days</button>;
        })}</div></div>
        <section className="charts historical-charts" aria-label="Historical performance analytics">
          <Trend items={dashboard.over_time} />
          <Bars title="Results by client" items={dashboard.by_client} />
          <Bars title="Results by campaign" items={dashboard.by_campaign} />
          <Bars title="Results by dialer" items={dashboard.by_dialer} />
          <Bars title="Agent performance" items={dashboard.by_agent} />
          <Bars title="Team performance" items={dashboard.by_team} />
          <Bars title="Calibration usage" items={dashboard.by_calibration} />
        </section>
        <section className="supplemental-metrics"><Metric label="Average audio duration" value={formatDuration(summary.average_audio_duration ?? null)} detail="" tone="coral" /></section>
        <TokenCosts refreshKey={refreshKey} />
        <WorkerPerformance refreshKey={refreshKey} />
        <section className="analytics-tabs" aria-label="Analytics sections">
          {([['insights','Analytics & Insights'],['agents','Agent Performance'],['campaigns','Campaign Performance'],['dispositions','Disposition Analysis'],['progress','Progress Tracking']] as Array<[AnalyticsTab,string]>).map(([key,label]) => <button key={key} className={analyticsTab === key ? "active" : ""} onClick={() => setAnalyticsTab(key)}>{label}</button>)}
        </section>
        {analyticsTab === "insights" && <section className="analytics-primary"><Scorecard items={dashboard.scorecard || []} /><TrendChart dashboard={dashboard} range={trendRange} setRange={setTrendRange} /></section>}
        {analyticsTab === "agents" && <section className="analytics-primary single"><Bars title="Agent Performance" items={dashboard.by_agent} /></section>}
        {analyticsTab === "campaigns" && <section className="analytics-primary single"><Bars title="Campaign Performance" items={dashboard.by_campaign} /></section>}
        {analyticsTab === "dispositions" && <section className="analytics-primary single"><DispositionCard items={dashboard.by_disposition} /></section>}
        {analyticsTab === "progress" && <section className="analytics-primary single"><TrendChart dashboard={dashboard} range={trendRange} setRange={setTrendRange} /></section>}

        <section className="analytics-secondary"><DispositionCard items={dashboard.by_disposition} /><Bars title="Team Performance" items={dashboard.by_team} /></section>
        <div ref={callsPreviewRef} aria-label="Recent transferred calls">
          {overviewCallsVisible && (callsState === "ready" || calls.length > 0)
            ? <><Calls items={calls} onOpen={setSelected} />{callsState === "loading" && <p role="status">Refreshing call records…</p>}</>
            : <section className="section-block"><h2>Transferred calls</h2><p role="status">{!overviewCallsVisible ? "Call records load as you reach this section." : callsState === "error" ? "Call records could not be loaded. Refresh data to retry." : "Loading call records…"}</p></section>}
        </div>
        </>}
        {page === "evaluations" && <section className="subpage">
          <PageIntro title="Call evaluations" copy="Every transferred call imported from the dialer, with concise findings and source metadata." />
          <EvaluationRows items={calls} onOpen={setSelected} />
        </section>}
        {page === "review" && <section className="subpage">
          <PageIntro title="Human review" copy="Resolve only the calls where evidence or routing needs a person’s judgment." />
          <div className="pipeline-note">{calls.filter((x) => (x.final_result || x.overall_status) === "REVIEW_REQUIRED").length} calls are awaiting review. Open a call to inspect its transcript, approve it, or override its score.</div>
          <EvaluationRows items={calls.filter((x) => (x.final_result || x.overall_status) === "REVIEW_REQUIRED")} onOpen={setSelected} />
        </section>}
        {page === "performance" && <section className="subpage"><PageIntro title="Agents, Teams & Campaigns" copy="Filtered evaluated-call volume by agent, team and campaign." /><section className="charts historical-charts" aria-label="Agent, team and campaign performance"><Bars title="Agent Performance" items={dashboard.by_agent} /><Bars title="Team Performance" items={dashboard.by_team} /><Bars title="Campaign Performance" items={dashboard.by_campaign} /></section></section>}
        {page === "analytics" && <section className="subpage"><PageIntro title="Analytics" copy="Quality trends and real disposition outcomes." /><section className="analytics-primary"><TrendChart dashboard={dashboard} range={trendRange} setRange={setTrendRange} /><DispositionCard items={dashboard.by_disposition} /></section></section>}
        {page === "calibrations" && <section className="subpage"><PageIntro title="Calibrations" copy="Active dialer-specific grading calibrations." /><div className="calibration-grid">{dashboard.calibrations.map((item) => <article className="calibration-card" key={item.dialer}><b>{item.dialer}</b><h3>{item.program} calibration</h3><p>{item.evaluated} evaluated calls</p><small>{item.passed} pass · {item.partial} partial · {item.failed} fail · {item.needs_review} review</small></article>)}</div></section>}
        {page === "reports" && <section className="subpage"><PageIntro title="Reports" copy="Filtered evaluations ready for detailed inspection and export workflows." /><EvaluationRows items={calls} onOpen={setSelected} /></section>}
        {page === "settings" && <section className="subpage"><PageIntro title="Settings" copy="Operational controls remain protected by the existing backend authorization." /><div className="settings-links"><button onClick={() => setPage("intake")}>Dialer intake</button><button onClick={() => setPage("regrade")}>Timestamp regrading</button></div></section>}
        {page === "transfers" && <TransferQa key={refreshKey} canReview={canReview} onOpenEvaluation={setSelected} />}
        {page === "intake" && <IntakePage />}
        {page === "regrade" && <RegradePage />}
        {page === "failed" && <FailedCalls canReview={canReview} onOpen={setSelected} />}
      </main>
      {selected && (
        <Drawer key={selected} id={selected} canReview={canReview} onReviewed={() => setRefreshKey((value) => value + 1)} close={() => setSelected(null)} />
      )}
      <QaAssistant filters={filters} page={page} evaluationId={selected} onOpenEvaluation={setSelected} />
    </div>
  );
}

export default App;
