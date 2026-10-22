import { useEffect, useState } from "react";
import { api } from "./api";

type Operation = {
  completed: number; failed: number; active: number; average_seconds: number;
};
type Worker = {
  worker_id: string;
  updated_at: string;
  metrics: {
    operations: Partial<Record<"transcription" | "grading", Operation>>;
    throughput_per_hour: Partial<Record<"transcription" | "grading", number>>;
    uptime_seconds: number;
  };
};
const validOperation = (operation: Operation | undefined) => operation === undefined || (
  operation !== null && [operation.completed, operation.failed, operation.active].every(value => Number.isSafeInteger(value) && value >= 0) &&
  Number.isFinite(operation.average_seconds) && operation.average_seconds >= 0
);

export default function WorkerPerformance({ refreshKey }: { refreshKey: number }) {
  const [workers, setWorkers] = useState<Worker[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    setWorkers(null); setError("");
    const load = async () => {
      if (pending) return;
      pending = true;
      try {
        const result = await api<{ workers: Worker[] }>("/api/v1/worker/metrics", { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!Array.isArray(result.workers) || result.workers.some(worker =>
          typeof worker.worker_id !== "string" || !Number.isFinite(Date.parse(worker.updated_at)) ||
          !worker.metrics?.operations || !worker.metrics.throughput_per_hour ||
          !validOperation(worker.metrics.operations.transcription) || !validOperation(worker.metrics.operations.grading) ||
          ![worker.metrics.throughput_per_hour.transcription, worker.metrics.throughput_per_hour.grading]
            .every(value => value === undefined || (Number.isFinite(value) && value >= 0)))) {
          throw new Error("Invalid worker metrics response");
        }
        setWorkers(result.workers); setError("");
      } catch {
        if (!controller.signal.aborted) {
          setWorkers(null); setError("Worker metrics could not be loaded. Retrying automatically.");
        }
      } finally { pending = false; }
    };
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [refreshKey]);

  return <section className="calibration-section" aria-label="Worker performance" data-help="Reported transcription and grading activity from workers. These figures are independent of the current call filters." tabIndex={0}>
    <div className="analytics-heading"><div><h2>Worker performance</h2><p>Transcription and grading telemetry across worker processes. Updates every 10 seconds.</p></div></div>
    {error && <p role="status">{error}</p>}
    {!workers && !error && <p role="status">Loading worker metrics…</p>}
    {workers?.length === 0 && <p>No worker metrics published yet.</p>}
    {workers?.map(worker => {
      const age = Date.now() - Date.parse(worker.updated_at);
      const fresh = age >= 0 && age < 120000;
      return <article key={worker.worker_id} className="panel">
        <h3>Worker {worker.worker_id.slice(0, 12)} · {fresh ? "Recently updated" : "Stale snapshot"}</h3>
        <p>Last update: {new Date(worker.updated_at).toLocaleString()}</p>
        <div className="metrics overview-metrics">
          {(["transcription", "grading"] as const).map(operation => {
            const stats = worker.metrics.operations[operation];
            const throughput = worker.metrics.throughput_per_hour[operation];
            return <div className="metric" key={operation}>
              <h4>{operation === "transcription" ? "Transcription" : "Grading"}</h4>
              {stats ? <><strong>{stats.completed.toLocaleString()} completed</strong>
                <p>{stats.failed} failed · {fresh ? stats.active : "Unavailable"} active · {stats.average_seconds.toFixed(2)}s average</p>
                <p>{throughput == null ? "Throughput unavailable" : `${throughput.toFixed(2)} operations/hour at last snapshot`}</p>
              </> : <p>Metrics unavailable</p>}
            </div>;
          })}
        </div>
      </article>;
    })}
  </section>;
}
