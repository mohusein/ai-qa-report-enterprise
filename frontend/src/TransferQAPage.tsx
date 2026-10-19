import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import "./transfer-qa.css";

type Item = {
  evaluation_id: number;
  final_decision?: "PASS" | "FAIL";
  general_qa_decision: string | null;
  blockers: { code: string; reasons?: string[] }[];
  transfer: { authoritative_xfer: boolean; completion: string; disposition_label: string };
};
type Report = {
  summary: { total_candidates: number; confirmed_xfer: number; finalized: number; pass_count: number; fail_count: number; blocked: number };
  contract: { approved: boolean };
  decisions: Item[];
  blockers: Item[];
  write_enabled: boolean;
};

export function validateTransferReport(value: unknown): Report {
  const data = value as Report;
  if (!data || typeof data !== "object" || !data.summary || !data.contract ||
      typeof data.contract.approved !== "boolean" || data.write_enabled !== false ||
      !Array.isArray(data.decisions) || !Array.isArray(data.blockers)) throw new Error("Transfer QA response is unavailable or incompatible.");
  const s = data.summary;
  if (![s.total_candidates, s.confirmed_xfer, s.finalized, s.pass_count, s.fail_count, s.blocked].every(n => Number.isSafeInteger(n) && n >= 0) ||
      s.finalized !== s.pass_count + s.fail_count || s.total_candidates !== s.finalized + s.blocked || s.confirmed_xfer > s.total_candidates ||
      data.decisions.length !== s.finalized || data.blockers.length !== s.blocked) throw new Error("Transfer QA counts could not be verified.");
  const validItem = (r: Item) => r && Number.isSafeInteger(r.evaluation_id) && r.evaluation_id > 0 &&
    r.transfer && typeof r.transfer.disposition_label === "string" && typeof r.transfer.completion === "string" &&
    (r.general_qa_decision === null || typeof r.general_qa_decision === "string") && Array.isArray(r.blockers) &&
    r.blockers.every(b => b && typeof b.code === "string" && (b.reasons === undefined || (Array.isArray(b.reasons) && b.reasons.every(reason => typeof reason === "string"))));
  if (!data.decisions.every(r => validItem(r) && (r.final_decision === "PASS" || r.final_decision === "FAIL")) ||
      !data.blockers.every(r => validItem(r) && r.final_decision === undefined) ||
      new Set([...data.decisions, ...data.blockers].map(r => r.evaluation_id)).size !== s.total_candidates ||
      data.decisions.filter(r => r.final_decision === "PASS").length !== s.pass_count) throw new Error("Transfer QA decisions could not be verified.");
  return data;
}

const PAGE_SIZE = 50;
function PageControls({ label, page, count, change }: { label: string; page: number; count: number; change: (page: number) => void }) {
  if (count <= PAGE_SIZE) return null;
  const last = Math.ceil(count / PAGE_SIZE) - 1;
  return <nav className="transfer-pagination" aria-label={`${label} pages`}>
    <span>Showing {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, count)} of {count}</span>
    <button disabled={page === 0} onClick={() => change(0)} aria-label={`${label} first page`}>First</button>
    <button disabled={page === 0} onClick={() => change(page - 1)} aria-label={`${label} previous page`}>Previous</button>
    <span>Page {page + 1} of {last + 1}</span>
    <button disabled={page === last} onClick={() => change(page + 1)} aria-label={`${label} next page`}>Next</button>
    <button disabled={page === last} onClick={() => change(last)} aria-label={`${label} last page`}>Last</button>
  </nav>;
}

export default function TransferQAPage() {
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [finalPage, setFinalPage] = useState(0), [blockedPage, setBlockedPage] = useState(0);
  const [idQuery, setIdQuery] = useState("");
  const finals = useMemo(() => data?.decisions.filter(row => String(row.evaluation_id).includes(idQuery.trim())) || [], [data, idQuery]);
  const blocked = useMemo(() => data?.blockers.filter(row => String(row.evaluation_id).includes(idQuery.trim())) || [], [data, idQuery]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setData(null); setError(""); setFinalPage(0); setBlockedPage(0);
    // StrictMode's first setup is cancelled before starting the expensive GET.
    const timer = window.setTimeout(() => {
      api<unknown>("/api/v1/transfer-qa", { signal: controller.signal })
        .then(value => { if (!controller.signal.aborted) setData(validateTransferReport(value)); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Transfer QA could not be loaded."); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [refresh]);
  return <section className="transfer-qa" aria-label="Transferred-call QA">
    <div className="section-heading"><div><h2>Transferred-call QA</h2><p>Existing transfer decisions and blocked work. This report is read-only and covers all transfer candidates, independently of Overview filters.</p></div>
      <button className="refresh-button" onClick={() => setRefresh(n => n + 1)} disabled={loading}>{loading ? "Loading…" : "Refresh Transfer QA"}</button></div>
    {loading && <p role="status">Loading transfer evidence… This report may take a moment.</p>}
    {error && <p role="alert">{error} Use Refresh Transfer QA to retry.</p>}
    {data && <>
      <p>Finalized decisions: <b data-transfer-count="finalized">{data.summary.finalized}</b> · PASS: <b data-transfer-count="pass_count">{data.summary.pass_count}</b> · FAIL: <b data-transfer-count="fail_count">{data.summary.fail_count}</b></p>
      <p>XFER candidates: <b data-transfer-count="total_candidates">{data.summary.total_candidates}</b> · Call-bound XFER records: <b data-transfer-count="confirmed_xfer">{data.summary.confirmed_xfer}</b> · Evidence/policy blockers: <b data-transfer-count="blocked">{data.summary.blocked}</b></p>
      {!data.contract.approved && <p role="status">Transfer scope and rubric mapping require business approval. Existing QA and human decisions are preserved.</p>}
      <label className="transfer-record-search">Find evaluation ID <input value={idQuery} inputMode="numeric" onChange={event => { setIdQuery(event.target.value); setFinalPage(0); setBlockedPage(0); }} placeholder="Search both tables" /></label>
      <a className="transfer-export" href="/api/v1/transfer-qa/decisions.csv">Download finalized decisions CSV</a>
      <h3>Finalized PASS / FAIL</h3><div className="table-wrap"><table data-testid="transfer-finals"><thead><tr><th>Evaluation</th><th>Final decision</th><th>Transfer evidence</th></tr></thead><tbody>{finals.slice(finalPage * PAGE_SIZE, (finalPage + 1) * PAGE_SIZE).map(r => <tr key={r.evaluation_id}><td>{r.evaluation_id}</td><td>{r.final_decision}</td><td>{r.transfer.disposition_label}; completion {r.transfer.completion}</td></tr>)}</tbody></table></div>
      <PageControls label="Finalized decisions" page={finalPage} count={finals.length} change={setFinalPage} />
      <h3>Blocked work — no final decision recorded</h3><p>These calls remain in the workload and are excluded from finalized PASS/FAIL counts.</p>
      <div className="table-wrap"><table data-testid="transfer-blockers"><thead><tr><th>Evaluation</th><th>Evidence or policy needed</th><th>Preserved general QA decision</th></tr></thead><tbody>{blocked.slice(blockedPage * PAGE_SIZE, (blockedPage + 1) * PAGE_SIZE).map(r => <tr key={r.evaluation_id}><td>{r.evaluation_id}</td><td>{r.blockers.map(b => `${b.code}${b.reasons?.length ? `: ${b.reasons.join("; ")}` : ""}`).join("; ")}</td><td>{r.general_qa_decision || "No finalized source decision"}</td></tr>)}</tbody></table></div>
      <PageControls label="Blocked work" page={blockedPage} count={blocked.length} change={setBlockedPage} />
      {idQuery && finals.length + blocked.length === 0 && <p role="status">No evaluations match this ID.</p>}
    </>}
  </section>;
}
