import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { validateTransferReport, type TransferReport } from "./transferReport";

export default function TransferQaReport({ refreshKey = 0 }: { refreshKey?: number }) {
  const [report, setReport] = useState<TransferReport | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const pending = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    pending.current = true;
    setLoading(true);
    setReport(null);
    setError("");
    // Defer the GET so StrictMode can cancel its first setup before loading.
    const timer = window.setTimeout(() => {
      api<unknown>("/api/v1/transfer-qa", { signal: controller.signal, cache: "no-store" })
        .then(value => { if (!controller.signal.aborted) setReport(validateTransferReport(value)); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "QA decisions could not be loaded."); })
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
  return <section className="subpage qa-workflow transfer-qa" aria-label="QA decisions report" aria-busy={loading}>
    <div className="section-heading">
      <h2>Transferred-call QA</h2>
      <button type="button" className="refresh-button" aria-label="Refresh QA decisions" disabled={loading} onClick={refreshDecisions}>
        {loading ? "Refreshing QA decisions…" : "Refresh QA decisions"}
      </button>
    </div>
    {loading && <p role="status">Refreshing QA decisions…</p>}
    {error && <p role="alert">{error} Use Refresh QA decisions to retry.</p>}
    {report && !loading && <p role="status">QA decisions loaded.</p>}
    {report && <>
      <p>Finalized decisions: <b data-transfer-count="finalized">{report.summary.finalized}</b> · PASS: <b data-transfer-count="pass_count">{report.summary.pass_count}</b> · FAIL: <b data-transfer-count="fail_count">{report.summary.fail_count}</b></p>
      <p>XFER candidates: <b data-transfer-count="total_candidates">{report.summary.total_candidates}</b> · Call-bound XFER records: <b data-transfer-count="confirmed_xfer">{report.summary.confirmed_xfer}</b> · Evidence/policy blockers: <b data-transfer-count="blocked">{report.summary.blocked}</b></p>
      {!report.contract.approved && <p role="status">Transfer scope and rubric mapping require business approval. Existing QA and human decisions are preserved.</p>}
      <h3>Finalized PASS / FAIL</h3>
      <div className="table-wrap"><table data-testid="transfer-finals">
        <thead><tr><th>Evaluation</th><th>Final decision</th><th>Transfer evidence</th></tr></thead>
        <tbody>{report.decisions.map((row) => <tr key={row.evaluation_id}><td>{row.evaluation_id}</td><td>{row.final_decision}</td><td>{row.transfer.disposition_label}; completion {row.transfer.completion}</td></tr>)}</tbody>
      </table></div>
      <h3>Blocked work — no final decision recorded</h3>
      <p>These calls remain in the workload and are excluded from finalized PASS/FAIL counts.</p>
      <div className="table-wrap"><table data-testid="transfer-blockers">
        <thead><tr><th>Evaluation</th><th>Evidence or policy needed</th><th>Preserved general QA decision</th></tr></thead>
        <tbody>{report.blockers.map((row) => <tr key={row.evaluation_id}><td>{row.evaluation_id}</td><td>{row.blockers.map((blocker) => `${blocker.code === "awaiting_adjudication" ? "Manual review" : blocker.code}${blocker.reasons?.length ? `: ${blocker.reasons.join("; ")}` : ""}`).join("; ")}</td><td>{row.general_qa_decision || "No finalized source decision"}</td></tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}
