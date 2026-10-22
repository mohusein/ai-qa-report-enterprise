import type { ReactNode } from "react";
import type { Dashboard } from "./types";
import "./performanceInsights.css";
import { helpForLabel } from "./tooltipHelp";

type Props = {
  dashboard: Dashboard;
  quality: ReactNode;
  outcomes: ReactNode;
  breakdowns: ReactNode;
  activeFilterCount: number;
  loading: boolean;
  onRefresh: () => void;
};

export default function PerformanceInsights({ dashboard, quality, outcomes, breakdowns, activeFilterCount, loading, onRefresh }: Props) {
  return <section className="subpage insights-page" aria-label="Performance and insights" aria-busy={loading}>
    <div className="insights-intro">
      <div><p className="eyebrow">QUALITY · PEOPLE · CALIBRATION</p>
        <h2>The full performance picture</h2>
        <p>Follow call quality, compare agents and teams, and review calibration results in one place.</p>
      </div>
      <button type="button" className="secondary" onClick={onRefresh} disabled={loading}>{loading ? "Refreshing…" : "↻ Refresh data"}</button>
    </div>
    <div className="insights-scope" role="status">
      <span><strong>{dashboard.summary.total.toLocaleString()}</strong> evaluated calls</span>
      <span>{activeFilterCount ? `${activeFilterCount} active ${activeFilterCount === 1 ? "filter" : "filters"}` : "All available records"}</span>
      <span>Filters apply to every section</span>
    </div>
    <nav className="insights-section-links" aria-label="Performance sections">
      <a href="#insights-quality" data-help={helpForLabel("Quality & outcomes")}>Quality &amp; outcomes <span>01</span></a>
      <a href="#insights-people" data-help={helpForLabel("People & campaigns")}>People &amp; campaigns <span>02</span></a>
      <a href="#insights-calibrations" data-help={helpForLabel("Calibrations")}>Calibrations <span>03</span></a>
    </nav>
    <section id="insights-quality" className="insights-section" aria-labelledby="insights-quality-title">
      <div className="insights-section-heading"><span>01</span><div><h2 id="insights-quality-title" tabIndex={0} data-help={helpForLabel("Quality & outcomes")}>Quality &amp; outcomes</h2><p>QA scores, pass and review trends, and call dispositions.</p></div></div>
      <div className="insights-quality-grid">{quality}{outcomes}</div>
    </section>
    <section id="insights-people" className="insights-section" aria-labelledby="insights-people-title">
      <div className="insights-section-heading"><span>02</span><div><h2 id="insights-people-title" tabIndex={0} data-help={helpForLabel("People & campaigns")}>Agents, teams &amp; campaigns</h2><p>Compare evaluated-call volume. Expand a ranking to see every result.</p></div></div>
      <div className="insights-breakdowns">{breakdowns}</div>
    </section>
    <section id="insights-calibrations" className="insights-section" aria-labelledby="insights-calibrations-title">
      <div className="insights-section-heading"><span>03</span><div><h2 id="insights-calibrations-title" tabIndex={0} data-help={helpForLabel("Calibrations")}>Calibration results</h2><p>Dialer-specific grading results for the same selected calls.</p></div></div>
      <div className="insights-calibrations">
        {dashboard.calibrations.map(item => <article className="insights-calibration" key={item.dialer}>
          <header><div><span className="insights-dialer">{item.dialer.replaceAll("_", " ")}</span><h3>{item.program} calibration</h3></div><p><strong>{item.evaluated.toLocaleString()}</strong> evaluated calls</p></header>
          <dl>
            <div className="is-pass"><dt>Pass</dt><dd>{item.passed.toLocaleString()}</dd></div>
            {item.partial > 0 && <div><dt>Partial</dt><dd>{item.partial.toLocaleString()}</dd></div>}
            <div className="is-fail"><dt>Fail</dt><dd>{item.failed.toLocaleString()}</dd></div>
            <div className="is-review"><dt>Review required</dt><dd>{item.needs_review.toLocaleString()}</dd></div>
          </dl>
        </article>)}
        {!dashboard.calibrations.length && <div className="insights-empty">No calibration results match these filters.</div>}
      </div>
    </section>
  </section>;
}
