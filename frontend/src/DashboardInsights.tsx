import { useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import type { Dashboard, MetricPoint } from "./types";
import "./dashboardInsights.css";
import { helpForLabel } from "./tooltipHelp";

type View = "quality" | "people" | "campaigns" | "calibrations" | "activity";
const views: Array<[View, string]> = [["quality", "Quality & outcomes"], ["people", "People"], ["campaigns", "Campaigns & clients"], ["calibrations", "Calibrations"], ["activity", "Activity"]];

export function dashboardDateRange(days: number, now = new Date()) {
  const start = new Date(now); start.setDate(start.getDate() - days + 1);
  const localDate = (value: Date) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(value.getDate()).padStart(2, "0")}`;
  return { date_from: localDate(start), date_to: localDate(now) };
}

export function latestAvailableRange(days: number, latest: string) {
  const [year, month, day] = latest.split("-").map(Number);
  return dashboardDateRange(days, new Date(year, month - 1, day, 12));
}

type Props = {
  dashboard: Dashboard;
  loading?: boolean;
  error?: string;
  onRetry?: () => void;
  activeFilterCount: number;
  dateFrom: string;
  dateTo: string;
  onDates: (range: { date_from: string; date_to: string } | null) => void;
  duration: string;
  quality: ReactNode;
  scorecard: ReactNode;
  outcomes: ReactNode;
  activity: ReactNode;
  bars: (title: string, items: MetricPoint[]) => ReactNode;
};

export default function DashboardInsights({ dashboard, activeFilterCount, dateFrom, dateTo, onDates, duration, quality, scorecard, outcomes, activity, bars, loading = false, error = "", onRetry }: Props) {
  const [view, setView] = useState<View>("quality");
  const tabs = useRef<Array<HTMLButtonElement | null>>([]);
  const hasFrom = !!dateFrom && dateFrom !== "1969-01-01";
  const hasTo = !!dateTo && dateTo !== "2100-01-01";
  const hasDateRange = hasFrom || hasTo;
  const rangeDescription = hasFrom && hasTo ? `${dateFrom} through ${dateTo}`
    : hasFrom ? `From ${dateFrom}` : hasTo ? `Through ${dateTo}` : "All available dates";
  const available = !loading && !error ? dashboard.available_date_range : null;
  function moveTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % views.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + views.length) % views.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = views.length - 1;
    else return;
    event.preventDefault(); setView(views[next][0]); tabs.current[next]?.focus();
  }
  return <section className="dashboard-insights" aria-labelledby="dashboard-insights-title" aria-busy={loading}>
    <header className="dashboard-insights-heading">
      <div><span className="section-kicker">CALL QUALITY &amp; PERFORMANCE</span><h2 id="dashboard-insights-title">Dashboard insights</h2>
        <p>One place for quality, people, campaigns, and calibration results.</p></div>
      <div className="dashboard-date-presets" role="group" aria-label="Dashboard date range">
        {[7, 30, 90].map(days => { const range = dashboardDateRange(days); return <button type="button" key={days} aria-pressed={dateFrom === range.date_from && dateTo === range.date_to} onClick={() => onDates(range)}>{days} days</button>; })}
        <button type="button" aria-pressed={dateFrom === "1969-01-01" && dateTo === "2100-01-01"} onClick={() => onDates(null)}>All dates</button>
      </div>
    </header>
    <div className="dashboard-insights-scope"><span>{activeFilterCount ? `${activeFilterCount} active ${activeFilterCount === 1 ? "filter" : "filters"}` : "All available records"} · Filters apply to every view</span><span>Average audio <strong>{loading ? "Updating…" : error ? "Unavailable" : duration}</strong></span></div>
    <div className="dashboard-insights-scope"><span>Selected dates: {rangeDescription}</span>{available && <span>Available evaluated calls: {available.date_from} through {available.date_to}</span>}</div>
    <div className="dashboard-insights-tabs" role="tablist" aria-label="Dashboard insight views">
      {views.map(([key, label], index) => <button type="button" role="tab" data-help={helpForLabel(label, "tab")} key={key} id={`dashboard-tab-${key}`} aria-selected={view === key} aria-controls={`dashboard-panel-${key}`} tabIndex={view === key ? 0 : -1} ref={element => { tabs.current[index] = element; }} onKeyDown={event => moveTab(event, index)} onClick={() => setView(key)}>{label}</button>)}
    </div>
    <section className="dashboard-insights-panel" id={`dashboard-panel-${view}`} role="tabpanel" aria-labelledby={`dashboard-tab-${view}`} tabIndex={0}>
      {loading ? <div className="dashboard-insights-request" role="status"><span className="insights-loading-mark" aria-hidden="true" /><div><h3>Loading {views.find(([key]) => key === view)?.[1].toLowerCase()}…</h3><p>Updating results for the selected filters.</p></div></div>
        : error ? <div className="dashboard-insights-request is-error" role="alert"><div><h3>Insights could not be loaded</h3><p>{error}</p><p>Your filters are preserved. Retry to load matching results.</p>{onRetry && <button type="button" onClick={onRetry}>Retry insights</button>}</div></div>
        : dashboard.summary.total === 0 ? <div className="dashboard-insights-request" role="status">
          <div><h3>No evaluated calls match these filters</h3>
            <p>{rangeDescription}</p>
            <p>{hasDateRange ? "No evaluations were found in this date range with the current filters. Older calls may be available."
              : "Try adjusting the campaign, agent, team, or other filters."}</p>
            {available && <><p>The latest matching evaluated call is dated {available.date_to}. Choose a range ending on that date:</p>
              <div className="dashboard-date-presets">{[7, 30].map(days => <button type="button" key={days} onClick={() => onDates(latestAvailableRange(days, available.date_to))}>Latest available {days} days</button>)}</div></>}
            {hasDateRange && <button type="button" onClick={() => onDates(null)}>View all dates</button>}
          </div>
        </div>
        : <>
      {view === "quality" && <><div className="dashboard-quality-grid">{quality}{outcomes}</div><div className="dashboard-scorecard">{scorecard}</div></>}
      {view === "people" && <div className="dashboard-breakdown-grid">{bars("Agent call volume", dashboard.by_agent)}{bars("Team call volume", dashboard.by_team)}</div>}
      {view === "campaigns" && <div className="dashboard-breakdown-grid">{bars("Campaign call volume", dashboard.by_campaign)}{bars("Client call volume", dashboard.by_client)}{bars("Dialer call volume", dashboard.by_dialer)}</div>}
      {view === "calibrations" && <>
        <div className="dashboard-calibration-grid">{dashboard.calibrations.map(item => <article className="dashboard-calibration-card" key={item.dialer}>
          <header><div><span>{item.dialer.replaceAll("_", " ")}</span><h3>{item.program} calibration</h3></div><p><strong>{item.evaluated.toLocaleString()}</strong> evaluated calls</p></header>
          <dl><div><dt>Pass</dt><dd>{item.passed.toLocaleString()}</dd></div><div><dt>Partial</dt><dd>{item.partial.toLocaleString()}</dd></div><div><dt>Fail</dt><dd>{item.failed.toLocaleString()}</dd></div><div><dt>Review required</dt><dd>{item.needs_review.toLocaleString()}</dd></div></dl>
        </article>)}</div>
        {!dashboard.calibrations.length && <p className="dashboard-insights-empty">No calibration results match these filters.</p>}
        <div className="dashboard-calibration-usage">{bars("Calibration usage", dashboard.by_calibration)}</div>
      </>}
      {view === "activity" && <><p className="dashboard-activity-note">Evaluated-call volume over the selected date range · Average audio {duration}</p>{activity}</>}
      </>}
    </section>
  </section>;
}
