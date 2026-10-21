import type { MetricPoint } from "./types";
import "./volumeTrend.css";

export default function VolumeTrend({ items }: { items: MetricPoint[] }) {
  const max = Math.max(...items.map(item => item.count), 1);
  const ticks = new Set([0, Math.round((items.length - 1) / 3), Math.round(2 * (items.length - 1) / 3), items.length - 1]);
  return <section className="chart-panel volume-panel">
    <div className="chart-title"><p className="eyebrow">VOLUME</p><h3>Calls graded over time</h3></div>
    {items.length ? <>
      <div className="volume-plot" role="img" aria-label={`Daily evaluated-call volume: ${items.length} dates. Full values in View daily counts.`} style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))`, columnGap: `${Math.min(2, 100 / items.length)}px` }}>
        {items.map((item, index) => <div className="volume-column" key={item.label}>
          <div className="volume-track"><i style={{ height: `${item.count / max * 100}%` }} title={`${item.label}: ${item.count} evaluated calls`} /></div>
          {ticks.has(index) && <span className={`volume-date ${index === 0 ? "first" : index === items.length - 1 ? "last" : ""}`}>{item.label}</span>}
        </div>)}
      </div>
      <details className="volume-values"><summary>View daily counts</summary><table><caption>Daily evaluated-call volume</caption><thead><tr><th scope="col">Date</th><th scope="col">Evaluated calls</th></tr></thead><tbody>{items.map(item => <tr key={item.label}><th scope="row">{item.label}</th><td>{item.count}</td></tr>)}</tbody></table></details>
    </> : <p className="dashboard-insights-empty">No evaluated calls match these filters.</p>}
  </section>;
}
