import { useEffect, useState } from "react";
import { api } from "./api";

type TransferReport = {
  summary: Record<"finalized" | "pass_count" | "fail_count" | "total_candidates" | "confirmed_xfer" | "blocked", number>;
  contract: { approved: boolean };
  decisions: Array<{ evaluation_id: number; final_decision: string; transfer: { disposition_label: string; completion: string } }>;
  blockers: Array<{ evaluation_id: number; general_qa_decision?: string; blockers: Array<{ code: string; reasons?: string[] }> }>;
};

// Restored from the original Transfer QA interface deployed on October 13.
export default function TransferQa() {
  const [report, setReport] = useState<TransferReport | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<TransferReport>("/api/v1/transfer-qa", { signal: controller.signal })
      .then(setReport)
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, []);
  return <section className="subpage qa-workflow transfer-qa">
    <h2>Transferred-call QA</h2>
    {error && <p role="alert">{error}</p>}
    {!report && !error && <p>Loading transfer evidence…</p>}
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
        <tbody>{report.blockers.map((row) => <tr key={row.evaluation_id}><td>{row.evaluation_id}</td><td>{row.blockers.map((blocker) => `${blocker.code}${blocker.reasons?.length ? `: ${blocker.reasons.join("; ")}` : ""}`).join("; ")}</td><td>{row.general_qa_decision || "No finalized source decision"}</td></tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}
