import { useState } from "react";
import CriterionPoints from "./CriterionPoints";
import "./focusedCriteria.css";

export function isPending(criterion: any): boolean {
  return String(criterion.status || "").trim().toLowerCase().replace(/[\s-]+/g, "_") === "review_required";
}

export function evidenceClip(evidence: any): { start: number; end: number } | null {
  const start = evidence.seek_seconds ?? evidence.start_seconds;
  const original = evidence.start_seconds;
  const end = evidence.end_seconds;
  if (![start, original, end].every(n => typeof n === "number" && Number.isFinite(n) && n >= 0) || end <= original) return null;
  const from = Math.max(0, start - 2);
  return { start: from, end: Math.min(start + end - original + 2, from + 30) };
}

export default function FocusedCriteria({ criteria, onClip, onStop }: {
  criteria: any[];
  onClip: (evidence: any, clip: { start: number; end: number }) => void;
  onStop?: () => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const [position, setPosition] = useState(0);
  const pending = criteria.filter(isPending);
  const queue = showAll || !pending.length ? criteria : pending;
  const index = Math.min(position, Math.max(0, queue.length - 1));
  const criterion = queue[index];
  if (!criterion) return <p>No criterion results available.</p>;
  const critical = pending.filter(c => String(c.severity).toLowerCase() === "critical").length;
  const saved = Array.isArray(criterion.evidence) ? criterion.evidence : [];
  const originals = Array.isArray(criterion.original_evidence) ? criterion.original_evidence : [];
  const evidence = saved.length ? saved : originals;
  const verified = saved.length > 0 && criterion.evidence_verified === true && !isPending(criterion);
  const originalFinding = criterion.saved_criterion_result || criterion.evidence_validation?.original_status || (isPending(criterion) ? criterion.result : undefined);
  return <div className="focused-criteria">
    <div className="focused-criteria-toolbar">
      <div><h4>Review one criterion at a time</h4><p>{pending.length} pending · {critical} critical · {criteria.length - pending.length} other saved results</p></div>
      {pending.length > 0 && <button type="button" aria-pressed={showAll} onClick={() => { onStop?.(); setShowAll(!showAll); setPosition(0); }}>{showAll ? "Focus pending criteria" : "Browse all criteria"}</button>}
    </div>
    <p className="focused-criteria-safeguard">Reviewing audio does not change a grade. Pending criteria retain their saved weights; no points or final decisions are awarded here.</p>
    <nav aria-label="Criterion review navigation">
      <button type="button" disabled={index === 0} onClick={() => { onStop?.(); setPosition(index - 1); }}>Previous criterion</button>
      <span aria-live="polite">{index + 1} of {queue.length} {showAll || !pending.length ? "criteria" : "pending criteria"}</span>
      <button type="button" disabled={index >= queue.length - 1} onClick={() => { onStop?.(); setPosition(index + 1); }}>Next criterion</button>
    </nav>
    <article className="focused-criterion" aria-live="polite">
      <p className="eyebrow">{criterion.criterion_id || criterion.key || "Criterion"} · {criterion.severity || "Severity unspecified"}</p>
      <h4>{criterion.description || criterion.name || criterion.key || "Saved criterion"}</h4>
      <p><strong>Saved status:</strong> {criterion.status || "Unavailable"} · <CriterionPoints criterion={criterion} /></p>
      {(criterion.expected_behavior || criterion.program_rule || criterion.rule) && <p><strong>Requirement:</strong> {criterion.expected_behavior || criterion.program_rule || criterion.rule}</p>}
      {criterion.conditional && <p><strong>Applies when:</strong> {criterion.conditional}</p>}
      <p><strong>{isPending(criterion) ? "Why review is required" : "Saved explanation"}:</strong> {criterion.rationale || criterion.reason || "No explanation recorded."}</p>
      {isPending(criterion) && originalFinding && <p className="focused-criteria-unverified">Earlier model finding: {String(originalFinding)}. This is not an approved final decision.</p>}
      {evidence.length > 0 ? <section aria-label="Criterion audio evidence">
        <h4>{verified ? "Saved evidence" : "Candidate evidence — unverified"}</h4>
        {!verified && <p className="focused-criteria-unverified">Use these excerpts to investigate. Their words, speaker roles, timing, or applicability may be unverified; they do not award points.</p>}
        {evidence.map((entry: any, n: number) => {
          const clip = evidenceClip(entry);
          return <div className="focused-criteria-excerpt" key={`${criterion.criterion_id}-${n}`}>
            <p><strong>{entry.speaker || entry.speaker_role || "Unknown speaker"}</strong> · {entry.timestamp || "Timestamp unavailable"}</p>
            <p>{entry.excerpt || "Excerpt unavailable"}</p>
            <button type="button" disabled={!clip} onClick={() => clip && onClip(entry, clip)}>Play short audio clip</button>
            <small>{clip ? "Up to 30 seconds, including surrounding context." : "A valid time interval is required. Use the full recording above."}</small>
          </div>;
        })}
      </section> : <p>{criterion.evidence_type === "ABSENCE" ? "Absence finding: check the complete recording and applicability; no supporting clip is recorded." : "No timestamped evidence is recorded. Inspect the full recording before making a decision."}</p>}
    </article>
    <details><summary>All saved criteria ({criteria.length})</summary>
      <ul className="focused-criteria-index">{criteria.map((c, n) => <li key={c.criterion_id || c.key || n}>
        <button type="button" onClick={() => { onStop?.(); setShowAll(true); setPosition(n); }}>{c.description || c.name || c.key || c.criterion_id}</button>
        <span>{c.status || "Unavailable"}</span><CriterionPoints criterion={c} />
      </li>)}</ul>
    </details>
  </div>;
}
