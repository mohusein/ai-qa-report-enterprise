import { FormEvent, useEffect, useRef, useState } from 'react';
import { api } from './api';
import './ScoreReview.css';

type Change = { revision: number; previous_score: number | null; revised_score: number; reason: string; changed_at: string };
type ScoreState = { agent_name?: string; original_score: number | null; previous_score: number | null; final_score: number | null; revision: number; history: Change[] };
const displayScore = (score: number | null) => score === null ? 'Not scored' : !Number.isFinite(score) || score < 0 || score > 100 ? 'Invalid score' : `${Number(score.toFixed(2))}%`;
const boundedScore = (value: string) => value.trim() === '' || !Number.isFinite(Number(value)) ? '' : Number(value) > 100 ? '100' : Number(value) < 0 ? '0' : value;

export default function ScoreReview({ evaluationId, onSaved }: { evaluationId: number; onSaved: () => void }) {
  const [state, setState] = useState<ScoreState | null>(null);
  const [score, setScore] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [saving, setSaving] = useState(false);
  const [reload, setReload] = useState(0);
  const inFlight = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    setState(null); setError(''); setSuccess(''); setReason(''); setScore('');
    api<ScoreState>(`/api/v1/evaluations/${evaluationId}/score-review`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) { setState(value); setScore(boundedScore(value.final_score === null ? '' : String(value.final_score))); } })
      .catch(error => { if (!controller.signal.aborted) setError(error.message || 'Unable to load the score review.'); });
    return () => controller.abort();
  }, [evaluationId, reload]);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!state || inFlight.current) return;
    setError(''); setSuccess('');
    const next = Number(score);
    if (!score.trim() || !Number.isFinite(next) || next < 0 || next > 100) { setError('Enter a score from 0 to 100.'); return; }
    if (next === state.final_score) { setError('Enter a score different from the current score.'); return; }
    if (reason.trim().length < 3) { setError('Explain why the score is changing.'); return; }
    inFlight.current = true; setSaving(true);
    try {
      const result = await api<ScoreState>(`/api/v1/evaluations/${evaluationId}/score-review`, {
        method: 'POST', body: JSON.stringify({ score: next, reason: reason.trim(), revision: state.revision }),
      });
      setState(result); setScore(boundedScore(String(result.final_score))); setReason('');
      setSuccess(`Score saved. Final agent score: ${displayScore(result.final_score)}.`);
      onSaved();
    } catch (error) { setError(error instanceof Error ? error.message : 'Score could not be saved.'); }
    finally { inFlight.current = false; setSaving(false); }
  }
  return <section id={`score-evaluation-${evaluationId}`} className="panel score-review" aria-label="Overall score evaluation">
    <p className="eyebrow">OVERALL SCORE EVALUATION</p>
    <h3>{state?.agent_name || 'Agent'} · Final score</h3>
    <p>Change the overall score without signing in. A reason is required and each change is recorded.</p>
    {state && <>
      <dl className="score-review-comparison">
        <div><dt>Original score</dt><dd>{displayScore(state.original_score)}</dd></div>
        <div><dt>Before latest change</dt><dd>{displayScore(state.previous_score)}</dd></div>
        <div className="score-review-final"><dt>Final agent score</dt><dd>{displayScore(state.final_score)}</dd></div>
      </dl>
      <form onSubmit={save} noValidate>
        <label htmlFor="overall-score">Revised overall score (%)</label>
        <input id="overall-score" type="number" min="0" max="100" step="0.01" value={score} disabled={saving} onChange={event => setScore(boundedScore(event.target.value))} aria-describedby="score-range" />
        <small id="score-range">Enter 0–100. Criterion results and pass/fail decisions are reviewed separately.</small>
        <label htmlFor="overall-score-reason">Reason for score change</label>
        <textarea id="overall-score-reason" value={reason} maxLength={2000} disabled={saving} onChange={event => setReason(event.target.value)} />
        <button type="submit" className="primary compact" disabled={saving}>{saving ? 'Saving score…' : 'Save revised score'}</button>
        {error && <p role="alert" className="form-error">{error}</p>}
        {success && <p role="status" className="success-text">{success}</p>}
      </form>
      {!!state.history.length && <details><summary>Score change history ({state.history.length})</summary>
        {state.history.slice().reverse().map(change => <div className="score-change" key={change.revision}>
          <b>{displayScore(change.previous_score)} → {displayScore(change.revised_score)}</b>
          <p>{change.reason}</p><small>{new Date(change.changed_at).toLocaleString()}</small>
        </div>)}
      </details>}
    </>}
    {!state && !error && <p role="status">Loading evaluation score…</p>}
    {error && <>{!state && <p role="alert" className="form-error">{error}</p>}<button className="secondary" disabled={saving} onClick={() => setReload(value => value + 1)}>Reload current score</button></>}
  </section>;
}
