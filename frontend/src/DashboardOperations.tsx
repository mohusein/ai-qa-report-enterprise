import TokenCosts from "./TokenCosts";
import WorkerPerformance from "./WorkerPerformance";
import "./dashboardOperations.css";

export default function DashboardOperations({ refreshKey }: { refreshKey: number }) {
  return <section className="dashboard-operations" aria-labelledby="dashboard-operations-title">
    <header className="dashboard-operations-heading">
      <div><span className="section-kicker">USAGE &amp; PROCESSING</span><h2 id="dashboard-operations-title">Operations</h2>
        <p>Recorded API usage and worker telemetry across the system.</p></div>
      <span className="operations-scope">Independent of call filters</span>
    </header>
    <div className="dashboard-operations-grid">
      <TokenCosts refreshKey={refreshKey} />
      <WorkerPerformance refreshKey={refreshKey} />
    </div>
  </section>;
}
