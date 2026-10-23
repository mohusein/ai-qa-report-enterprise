type EvidenceState = {
  status?: string;
  rationale?: string;
  reason?: string;
  evidence_type?: string;
  evidence_verified?: boolean;
  evidence?: unknown[];
  hold_reasons?: { code: string; message: string }[];
  evidence_validation_code?: string;
  evidence_validation_warning?: string;
  evidence_validation_reason?: string;
  branch_blockers?: Record<string, { rationale?: string; validation_code?: string }>;
};

export function evidenceStatusText(criterion: EvidenceState): string {
  const status = (criterion.status || '').toLowerCase();
  if (status === 'not_applicable') return 'Excluded from score under the calibration’s applicability rules.';
  const blockers = criterion.branch_blockers;
  if (blockers && typeof blockers === 'object' && !Array.isArray(blockers)) {
    const details = Object.entries(blockers).map(([field, proof]) =>
      `${field.replaceAll('_', ' ')}: ${proof?.rationale || 'answer not verified'}`);
    if (details.length) return `Waiting for a verified branch answer — ${details.join('; ')} Points remain pending. ${(criterion.hold_reasons || []).map(reason => reason.message).join(' ')}`.trim();
  }
  if (criterion.hold_reasons?.length) return criterion.hold_reasons.map(reason => reason.message).join(' ');
  const code = criterion.evidence_validation_code;
  if (code === 'excerpt_mismatch') return 'The supplied quote could not be matched to a valid transcript location. Evidence alignment needs review; points remain pending.';
  if (status === 'review_required' && criterion.evidence_type === 'ABSENCE') return 'A possible omission still needs verification of applicability and recording completeness. Points remain pending.';
  if (code === 'missing_positive_evidence') return 'No supporting quote was supplied for the claimed result. Points remain pending.';
  const warning = criterion.evidence_validation_warning || criterion.evidence_validation_reason;
  if (warning) return `Evidence needs review: ${warning}`;
  if (/branch answer could not be verified/i.test(criterion.rationale || criterion.reason || '')) return 'This question depends on an unresolved branch answer. Verify that answer first; points remain pending.';
  if (status === 'review_required' && (criterion.evidence_verified || criterion.evidence?.length)) return 'Transcript quotes are located. The criterion decision still requires review; points remain pending.';
  if (status === 'review_required') return 'The saved decision requires review. Evidence location and decision support may need verification; points remain pending.';
  if (criterion.evidence_type === 'ABSENCE') return criterion.reason || 'No supporting statement was found in the verified complete transcript.';
  return 'No verified supporting quote is stored for this criterion.';
}
