import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import "./transferQaReport.css";
import { validateTransferReport, type TransferReport } from "./transferReport";

export default function TransferQaReport({ refreshKey = 0, onLoadingChange }: { refreshKey?: number; onLoadingChange?: (loading: boolean) => void }) {
  const [report, setReport] = useState<TransferReport | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const pending = useRef(false);
  useEffect(() => {
    onLoadingChange?.(loading);
    return () => onLoadingChange?.(false);
  }, [loading, onLoadingChange]);
  useEffect(() => {
    const controller = new AbortController();
    pending.current = true;
    setLoading(true);
    setReport(null);
    setError("");
    // Defer the GET so StrictMode can cancel its first setup before loading.
    const timer = window.setTimeout(() => {
      api<unknown>("/api/v1/transfer-qa", { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(45000)]), cache: "no-store" })
        .then(value => { if (!controller.signal.aborted) setReport(validateTransferReport(value)); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason?.name === "TimeoutError" ? "Loading the report took too long. Please try again." : reason instanceof Error ? reason.message : "QA decisions could not be loaded."); })
        .finally(() => { if (!controller.signal.aborted) { pending.current = false; setLoading(false); } });
    }, 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [refreshKey, refresh]);

  function refreshDecisions() {
    if (pending.current) return;
    pending.current = true;
    setLoading(true);
    setRefresh(value => value + 1);
  }
  return <section className="subpage qa-workflow transfer-qa" id="finalized-transfer-report" aria-label="QA decisions report" aria-busy={loading}>
    <div className="section-heading">
      <div><span className="transfer-report-kicker">SAVED TRANSFER OUTCOMES</span><h2>Finalized transfer report</h2><p>Review final decisions and the evidence still needed for blocked calls.</p></div>
      <button type="button" className="refresh-button" aria-label="Refresh QA decisions" disabled={loading} onClick={refreshDecisions}>
        {loading ? "Refreshing QA decisions…" : "Refresh QA decisions"}
      </button>
    </div>
    {loading && <div className="transfer-report-loading" role="status" aria-live="polite">
      <div className="transfer-loading-heading"><span className="transfer-loading-spinner" aria-hidden="true" /><div><strong>Loading finalized transfer report</strong><p>Refreshing QA decisions… Retrieving saved decisions and evidence blockers. This may take a moment.</p></div></div>
      <div className="transfer-loading-skeleton" aria-hidden="true"><span /><span /><span /></div>
    </div>}
    {error && <p role="alert">{error} Use Refresh QA decisions to retry.</p>}
    {report && !loading && <p role="status">QA decisions loaded.</p>}
    {report && <>
      <div className="transfer-report-scope"><strong>Report scope</strong><p>This report covers the transfer workload and is independent of the call search above. PASS and FAIL are finalized transfer decisions. A recorded XFER disposition alone does not establish transfer completion.</p></div>
      <dl className="transfer-report-metrics">{([
        ["finalized", "Finalized decisions"], ["pass_count", "Pass"], ["fail_count", "Fail"],
        ["total_candidates", "XFER candidates"], ["confirmed_xfer", "Call-bound XFER records"], ["blocked", "Evidence / policy blockers"],
      ] as const).map(([key, label]) => <div key={key}><dt>{label}</dt><dd data-transfer-count={key}>{report.summary[key].toLocaleString()}</dd></div>)}</dl>
      {!report.contract.approved && <p role="status">Transfer scope and rubric mapping require business approval. Existing QA and human decisions are preserved.</p>}
      <h3>Finalized PASS / FAIL</h3><p className="transfer-report-help">Saved final decisions with the recorded transfer evidence. Scroll within the table to inspect more calls.</p>
      <div className="table-wrap transfer-report-scroll" role="region" aria-label="Finalized transfer decisions" tabIndex={0}><table data-testid="transfer-finals">
        <thead><tr><th>Evaluation</th><th>Final decision</th><th>Transfer evidence</th></tr></thead>
        <tbody>{report.decisions.map((row) => <tr key={row.evaluation_id}><td>{row.evaluation_id}</td><td><span className={`transfer-decision ${row.final_decision?.toLowerCase()}`}>{row.final_decision}</span></td><td>{row.transfer.disposition_label}; completion {row.transfer.completion}</td></tr>)}</tbody>
      </table></div>
      {!report.decisions.length && <p className="transfer-report-empty">No finalized transfer decisions are available.</p>}
      <h3>Blocked work — no final decision recorded</h3>
      <p>These calls remain in the workload and are excluded from finalized PASS/FAIL counts.</p>
      <div className="table-wrap transfer-report-scroll" role="region" aria-label="Blocked transfer calls" tabIndex={0}><table data-testid="transfer-blockers">
        <thead><tr><th>Evaluation</th><th>Evidence or policy needed</th><th>Preserved general QA decision</th></tr></thead>
        <tbody>{report.blockers.map((row) => <tr key={row.evaluation_id}><td>{row.evaluation_id}</td><td><details className="transfer-blocker-details"><summary>{row.blockers.length} evidence / policy {row.blockers.length === 1 ? "blocker" : "blockers"}</summary><p>{row.blockers.map((blocker) => `${blocker.code === "awaiting_adjudication" ? "Manual review" : blocker.code}${blocker.reasons?.length ? `: ${blocker.reasons.join("; ")}` : ""}`).join("; ")}</p></details></td><td>{row.general_qa_decision || "No finalized source decision"}</td></tr>)}</tbody>
      </table></div>
      {!report.blockers.length && <p className="transfer-report-empty">No blocked calls are reported.</p>}
    </>}
  </section>;
}
