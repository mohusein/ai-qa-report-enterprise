type Item = {
  evaluation_id: number;
  final_decision?: "PASS" | "FAIL";
  general_qa_decision: string | null;
  blockers: { code: string; reasons?: string[] }[];
  transfer: { authoritative_xfer: boolean; completion: string; disposition_label: string };
};
export type TransferReport = {
  summary: { total_candidates: number; confirmed_xfer: number; finalized: number; pass_count: number; fail_count: number; blocked: number };
  contract: { approved: boolean };
  decisions: Item[];
  blockers: Item[];
  write_enabled: boolean;
};

export function validateTransferReport(value: unknown): TransferReport {
  const data = value as TransferReport;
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

