"""Safe, resumable timestamp-evidence regrading jobs."""
from __future__ import annotations

import json
import argparse
import time
import math
from uuid import uuid4
from datetime import datetime, timedelta, timezone

from db import get_connection, save_evaluation, utc_now
from engine import QAEngine
from ingestion.call_grouping import combined_group_transcript
from ingestion.worker import evaluate_routed_call

GRADING_VERSION = "timestamp-evidence-v1"
DEBT_RANGE_GRADING_VERSION = "debt-range-timeline-v3"


class RegradeNoLongerEligible(RuntimeError):
    """A source/decision changed; preserve it without another provider request."""


class InvalidRegradeResult(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def recovery_schema_missing(conn):
    """Inspect required storage before any controlled claim or paid request."""
    required = {
        'RegradeItems': {'expected_grading_sha256', 'expected_evaluation_sha256',
            'expected_source_sha256', 'result_grading_sha256', 'result_evaluation_sha256',
            'lease_token', 'budget_usage_json', 'next_attempt_at'},
        'RegradeAttemptHistory': {'job_id', 'item_id', 'evaluation_id', 'attempt_number',
            'lease_token', 'started_at', 'completed_at', 'outcome', 'error_code',
            'budget_usage_json', 'elapsed_seconds'},
        'EvaluationGradeHistory': {'evaluation_id', 'call_uuid', 'grading_version',
            'snapshot_json', 'replaced_at', 'regrade_job_id'},
        'RegradeRepairHistory': {'job_id', 'item_id', 'evaluation_id', 'attempt_number',
            'repair_code', 'original_error_code', 'evaluation_sha256', 'source_sha256',
            'repair_evidence_json', 'created_at'},
    }
    missing = []
    if conn.backend == 'postgres':
        rows = conn.execute('''SELECT table_name,column_name FROM information_schema.columns
            WHERE table_schema=current_schema() AND table_name IN ('''+','.join('?' for _ in required)+')',
            tuple(t.lower() for t in required)).fetchall()
        present = {}
        for r in rows:
            present.setdefault(r['table_name'], set()).add(r['column_name'])
        for table, columns in required.items():
            missing.extend(table+'.'+c for c in sorted(columns-present.get(table.lower(), set())))
    else:
        for table, columns in required.items():
            present = {r[1] for r in conn.execute('PRAGMA table_info('+table+')').fetchall()}
            missing.extend(table+'.'+c for c in sorted(columns-present))
    return missing


def _source_fingerprint(conn, group_id, lock=False):
    from review_backlog import digest
    if lock and conn.backend == 'postgres':
        conn.execute('SELECT ingestion_id FROM CallGroupRecordings WHERE call_group_id=? FOR UPDATE',
                     (group_id,)).fetchall()
    # Include every recording input used by grouping/routing/audio validation.
    # Both membership and legacy direct group binding must be guarded. Select
    # their IDs first so large cohorts do not scan all raw transcripts per call.
    rows = conn.execute('''SELECT r.*,m.segment_order
        FROM IngestedRecordings r LEFT JOIN CallGroupRecordings m
        ON r.ingestion_id=m.ingestion_id AND m.call_group_id=?
        WHERE r.ingestion_id IN (
            SELECT ingestion_id FROM CallGroupRecordings WHERE call_group_id=?
            UNION SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id=?)
        ORDER BY r.ingestion_id'''
        + (' FOR UPDATE OF r' if lock and conn.backend == 'postgres' else ''), (group_id, group_id, group_id)).fetchall()
    return digest([dict(r) for r in rows])


def _dict(row) -> dict:
    return row.as_dict() if hasattr(row, "as_dict") else dict(row)


def _validate_replacement(analysis):
    """A completed item must represent a valid decision, never malformed output."""
    if not isinstance(analysis, dict):
        raise InvalidRegradeResult('invalid_regrade_result')
    status = analysis.get('overall_status')
    if status not in {'PASS', 'FAIL', 'PARTIAL_PASS', 'REVIEW_REQUIRED', 'NON_GRADABLE', 'HANGUP'}:
        raise InvalidRegradeResult('invalid_regrade_status')
    if status in {'PASS', 'FAIL', 'PARTIAL_PASS'}:
        score = analysis.get('score')
        criteria = analysis.get('criteria', [])
        if (type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 100
                or not isinstance(criteria, list)
                or any(not isinstance(c, dict) or str(c.get('status', '')).lower() == 'review_required'
                       for c in criteria) or analysis.get('review_required') is True):
            raise InvalidRegradeResult('incomplete_final_regrade_result')


def _record_attempt(conn, row, job_id, token, started_at, elapsed, budget):
    """Append redacted telemetry in the same transaction as the outcome."""
    current = conn.execute('SELECT status,error,budget_usage_json FROM RegradeItems WHERE item_id=? AND lease_token=?',
                           (row['item_id'], token)).fetchone()
    usage = vars(budget) if budget is not None else {}
    conn.execute('''INSERT INTO RegradeAttemptHistory(job_id,item_id,evaluation_id,attempt_number,
        lease_token,started_at,completed_at,outcome,error_code,budget_usage_json,elapsed_seconds)
        VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(lease_token) DO NOTHING''',
        (job_id, row['item_id'], row['evaluation_id'], row['attempts']+1, token, started_at, utc_now(),
         current['status'] if current else 'lease_lost', current['error'] if current else 'lease_lost',
         json.dumps(usage), elapsed))
    if current:
        aggregate = json.loads(current['budget_usage_json'] or '[]')
        aggregate.append(usage)
        conn.execute('UPDATE RegradeItems SET budget_usage_json=? WHERE item_id=? AND lease_token=?',
                     (json.dumps(aggregate), row['item_id'], token))


def _scope(program=None, grading_version=None):
    requested_program = str(program or "").strip().upper()
    version = str(grading_version or (DEBT_RANGE_GRADING_VERSION if requested_program == "DEBT" else GRADING_VERSION)).strip()
    return requested_program, version


def _eligible_rows(conn, requested_program, version):
    rows = conn.execute(
        """SELECT DISTINCT e.evaluation_id, e.grading_version,
                  COALESCE(e.calibration_program,e.detected_loan_type,'UNKNOWN') AS calibration,
                  COALESCE(e.overall_status,'UNKNOWN') AS result, r.filename
           FROM CallEvaluations e JOIN IngestedRecordings r ON r.call_group_id=e.call_group_id
           WHERE UPPER(COALESCE(r.raw_disposition,'')) = 'XFER'
             AND COALESCE(e.decision_source,'automatic') <> 'manual'
             AND COALESCE(e.reviewed,0)=0 AND COALESCE(e.review_status,'') <> 'reviewed'
             AND UPPER(COALESCE(e.calibration_program,e.detected_loan_type,'')) <> 'IDR'
             AND UPPER(COALESCE(r.metadata_json,'')) NOT LIKE '%%\"SOURCE_PROGRAM\": \"IDR\"%%'
             AND (?='' OR UPPER(COALESCE(e.calibration_program,e.detected_loan_type,''))=?)
             AND COALESCE(e.grading_version,'') <> ?
             AND NOT EXISTS (SELECT 1 FROM RegradeItems i JOIN RegradeJobs j ON j.job_id=i.job_id
                 WHERE i.evaluation_id=e.evaluation_id AND i.status IN ('queued','processing')
                   AND j.status IN ('running','paused'))
           ORDER BY e.evaluation_id"""
        , (requested_program, requested_program, version)
    ).fetchall()
    # A grouped call may have several recordings. Queue each evaluation once
    # and keep eligible_recordings consistent with the actual queue.
    rows = list({row["evaluation_id"]: row for row in rows}.values())
    return rows


def regrade_availability(program=None, grading_version=None):
    conn = get_connection()
    try:
        requested_program, version = _scope(program, grading_version)
        return len(_eligible_rows(conn, requested_program, version))
    finally:
        conn.close()


def create_regrade_job(
    batch_size: int = 10,
    sample: bool = False,
    program: str | None = None,
    grading_version: str | None = None,
    max_recordings: int | None = None,
) -> dict:
    conn = get_connection()
    now = utc_now()
    requested_program = str(program or "").strip().upper()
    version = str(
        grading_version
        or (DEBT_RANGE_GRADING_VERSION if requested_program == "DEBT" else GRADING_VERSION)
    ).strip()
    try:
        if getattr(conn, "backend", "sqlite") == "postgres":
            conn.execute("SELECT pg_advisory_xact_lock(48291038)")
        total = conn.execute("SELECT COUNT(*) FROM CallEvaluations").fetchone()[0]
        cursor = conn.execute(
            """INSERT INTO RegradeJobs(grading_version,status,batch_size,total_recordings,
               eligible_recordings,created_at,started_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?) RETURNING job_id""",
            (version, "running", max(1, min(int(batch_size), 100)), total, 0, now, now, now),
        )
        job_id = cursor.fetchone()[0]
        # XFER only; exclude explicitly identified IDR program data. A prior job/version
        # does not suppress insertion into a new auditable job.
        rows = _eligible_rows(conn, requested_program, version)
        if max_recordings is not None:
            if isinstance(max_recordings, bool) or not isinstance(max_recordings, int) or not 1 <= max_recordings <= len(rows):
                raise ValueError(f"Number to regrade must be a whole number from 1 to {len(rows)} currently available calls.")
        if sample:
            selected, seen = [], set()
            for row in rows:
                filename = str(row["filename"] or "")
                extensionless = "." not in filename.rsplit("/", 1)[-1]
                keys = [("calibration", str(row["calibration"]).upper()), ("result", str(row["result"]).upper())]
                if extensionless:
                    keys.append(("audio", "extensionless"))
                if any(key not in seen for key in keys):
                    selected.append(row)
                    seen.update(keys)
                if len(selected) >= 12:
                    break
            rows = selected
        if max_recordings is not None:
            rows = rows[:max_recordings]
        for row in rows:
            conn.execute(
                """INSERT INTO RegradeItems(job_id,evaluation_id,status,previous_grading_version,
                   new_grading_version,updated_at) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(job_id,evaluation_id) DO NOTHING""",
                (job_id, row["evaluation_id"], "queued", row["grading_version"], version, now),
            )
        status = "running" if rows else "completed"
        conn.execute("UPDATE RegradeJobs SET eligible_recordings=?,status=?,completed_at=?,updated_at=? WHERE job_id=?", (len(rows), status, None if rows else now, now, job_id))
        conn.commit()
        return {"job_id": job_id, "total_recordings": total, "eligible_recordings": len(rows), "status": status}
    finally:
        conn.close()


def set_job_status(job_id: int, action: str) -> dict:
    statuses = {"pause": "paused", "resume": "running"}
    conn = get_connection()
    try:
        job = conn.execute("SELECT status,grading_version FROM RegradeJobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise LookupError("Regrade job not found")
        if action == "stop":
            if job["status"] not in {"running", "paused", "stopped"}:
                raise ValueError(f"Cannot stop a {job['status']} regrade job")
            now = utc_now()
            conn.execute("UPDATE RegradeItems SET status='cancelled',completed_at=?,updated_at=? WHERE job_id=? AND status IN ('queued','retryable_error')", (now, now, job_id))
            conn.execute("UPDATE RegradeJobs SET status='stopped',completed_at=?,updated_at=? WHERE job_id=?", (now, now, job_id))
            conn.commit()
            return {"job_id": job_id, "status": "stopped"}
        if job["status"] == "stopped":
            raise ValueError("Stopped jobs cannot be resumed or retried. Start a new regrade instead.")
        if action == "retry_failed":
            if job['grading_version'].startswith('review-recovery-v1:'):
                raise ValueError('Controlled recovery retries are bounded by the immutable manifest')
            if job["status"] == "running":
                raise ValueError("Pause the running job before retrying failed calls")
            failed = conn.execute("SELECT COUNT(*) FROM RegradeItems WHERE job_id=? AND status='failed'", (job_id,)).fetchone()[0]
            if not failed:
                raise ValueError("This job has no failed calls to retry")
            conn.execute("UPDATE RegradeItems SET status='queued',error=NULL,updated_at=? WHERE job_id=? AND status='failed'", (utc_now(), job_id))
            status = "running"
        elif action in statuses:
            allowed = {"pause": {"running", "paused"}, "resume": {"paused", "running"}}
            if job["status"] not in allowed[action]:
                raise ValueError(f"Cannot {action} a {job['status']} regrade job")
            status = statuses[action]
        else:
            raise ValueError("Unsupported regrade action")
        conn.execute("UPDATE RegradeJobs SET status=?,completed_at=NULL,updated_at=? WHERE job_id=?", (status, utc_now(), job_id))
        conn.commit()
        return {"job_id": job_id, "status": status}
    finally:
        conn.close()


def job_status(job_id: int | None = None) -> dict:
    conn = get_connection()
    try:
        if job_id is None:
            job = conn.execute("SELECT * FROM RegradeJobs ORDER BY job_id DESC LIMIT 1").fetchone()
        else:
            job = conn.execute("SELECT * FROM RegradeJobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            return {"status": "not_started", "counts": {}}
        counts = conn.execute("SELECT status,COUNT(*) AS count FROM RegradeItems WHERE job_id=? GROUP BY status", (job["job_id"],)).fetchall()
        result = _dict(job)
        result["counts"] = {row["status"]: row["count"] for row in counts}
        done = sum(result["counts"].get(value, 0) for value in ("completed", "skipped", "failed", "review_required", "rolled_back", "cancelled"))
        result["progress_percentage"] = round(done / result["eligible_recordings"] * 100, 1) if result["eligible_recordings"] else 0
        return result
    finally:
        conn.close()


def process_regrade_batch(limit: int = 1, *, job_id: int | None = None) -> dict:
    from regrade_reports import claim_regrade, release_regrade, RegradeHeartbeat
    conn = get_connection()
    job_token = None
    job_heartbeat = None
    job_key = None
    stats = {"selected": 0, "completed": 0, "failed": 0, "review_required": 0, "skipped": 0}
    try:
        schema_job = conn.execute("SELECT job_id,grading_version FROM RegradeJobs WHERE (?=0 AND status='running') OR job_id=? ORDER BY job_id LIMIT 1",
                                  (job_id or 0, job_id or 0)).fetchone()
        if schema_job and schema_job['grading_version'].startswith('review-recovery-v1:'):
            missing = recovery_schema_missing(conn)
            if missing:
                conn.execute("UPDATE RegradeJobs SET status='paused',updated_at=? WHERE job_id=? AND status='running'",
                             (utc_now(), schema_job['job_id']))
                conn.commit()
                stats['blocked'] = 'schema_missing'
                stats['missing_schema'] = missing
                return stats
        stale = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
        conn.execute("UPDATE RegradeItems SET status='queued',lease_token=NULL,error='Recovered interrupted regrade lease',updated_at=? WHERE status='processing' AND updated_at<? AND (?=0 OR job_id=?) AND EXISTS (SELECT 1 FROM RegradeJobs j WHERE j.job_id=RegradeItems.job_id AND j.status IN ('running','paused'))", (utc_now(), stale, job_id or 0, job_id or 0))
        conn.commit()
        job = conn.execute("SELECT * FROM RegradeJobs WHERE status='running' AND (?=0 OR job_id=?) ORDER BY job_id LIMIT 1", (job_id or 0, job_id or 0)).fetchone()
        if not job:
            return stats
        controlled = job["grading_version"].startswith("review-recovery-v1:")
        if controlled:
            # Every consumer, including ingestion's regrade thread, observes the
            # same database lease. Multiple runners cannot exceed concurrency one.
            job_key = 'review-recovery-job:' + str(job['job_id'])
            job_token = claim_regrade(conn, job_key, 30)
            if job_token is None:
                return stats
            job_heartbeat = RegradeHeartbeat(job_key, job_token, 30)
            job_heartbeat.start()
            # An observed provider-wide block is not an item attempt. Preserve
            # queued calls and retry allowances until capacity can be used.
            import config
            from provider_reliability import provider_preflight, ProviderCooldown, ProviderQuotaBlocked
            try:
                provider_preflight(config.QA_PROVIDER, config.QA_MODEL)
            except ProviderCooldown as exc:
                stats['provider_blocked'] = 'provider_rate_limited'
                stats['retry_after_seconds'] = exc.retry_after
                return stats
            except ProviderQuotaBlocked:
                conn.execute("UPDATE RegradeJobs SET status='paused',updated_at=? WHERE job_id=? AND status='running'",
                             (utc_now(), job['job_id']))
                conn.commit()
                stats['provider_blocked'] = 'provider_quota_exhausted'
                return stats
        retry_cutoff = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
        rows = conn.execute(
            """SELECT i.*,e.* FROM RegradeItems i JOIN CallEvaluations e ON e.evaluation_id=i.evaluation_id
               WHERE i.job_id=? AND (i.status='queued' OR (i.status='retryable_error'
                   AND ((i.next_attempt_at IS NULL AND i.updated_at<?) OR i.next_attempt_at<=?)))
               ORDER BY i.item_id LIMIT ?""",
            (job["job_id"], retry_cutoff, utc_now(), 1 if controlled else max(1, int(limit))),
        ).fetchall()
        stats["selected"] = len(rows)
        for row in rows:
            now = utc_now()
            item_token = uuid4().hex
            claimed = conn.execute("UPDATE RegradeItems SET status='processing',lease_token=?,attempts=attempts+1,started_at=?,updated_at=? WHERE item_id=? AND status IN ('queued','retryable_error') AND EXISTS (SELECT 1 FROM RegradeJobs j WHERE j.job_id=RegradeItems.job_id AND j.status='running')", (item_token, now, now, row["item_id"]))
            conn.commit()
            if claimed.rowcount != 1:
                continue
            group_token = None
            heartbeat = None
            budget = None
            clock_started = time.monotonic()
            try:
                from review_backlog import manual, digest, evaluation_fingerprint
                from regrade_reports import claim_regrade, release_regrade, RegradeHeartbeat
                current = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?', (row['evaluation_id'],)).fetchone()
                if current is None or manual(dict(current)):
                    raise RegradeNoLongerEligible('manual_or_missing')
                if controlled and digest(current['grading_json']) != row['expected_grading_sha256']:
                    raise RegradeNoLongerEligible('baseline_changed')
                if (controlled and row['expected_evaluation_sha256']
                        and evaluation_fingerprint(current) != row['expected_evaluation_sha256']):
                    raise RegradeNoLongerEligible('baseline_changed')
                if controlled and row['attempts'] >= 2:
                    raise RuntimeError('retry_limit_exhausted')
                group_token = claim_regrade(conn, row['call_group_id'], 30)
                if group_token is None:
                    raise RegradeNoLongerEligible('group_busy')
                heartbeat = RegradeHeartbeat(row['call_group_id'], group_token, 30)
                heartbeat.start()
                group_before = conn.execute('SELECT group_status,grading_token,updated_at FROM CallGroups WHERE call_group_id=?', (row['call_group_id'],)).fetchone()
                if group_before is None or group_before['group_status'] in ('accumulating','grading') or group_before['grading_token']:
                    raise RegradeNoLongerEligible('group_busy')
                source_before = _source_fingerprint(conn, row['call_group_id'])
                if controlled and row['expected_source_sha256'] and source_before != row['expected_source_sha256']:
                    raise RegradeNoLongerEligible('source_changed_since_plan')
                transcript, _, metadata = combined_group_transcript(conn, row["call_group_id"])
                if not transcript or not transcript.strip():
                    raise RuntimeError("No stored transcript text is available for evidence-based regrading")
                if controlled:
                    from calibration_profiles import PROFILES
                    from calibration_routing import select_calibration
                    selected = select_calibration(metadata, transcript).get('selected_calibration')
                    profile = PROFILES.get(selected)
                    if not profile or selected != current['calibration_program']:
                        raise RegradeNoLongerEligible('authoritative_route_changed_or_missing')
                    json_rule = json.loads(current['grading_json'] or '{}').get('rubric_version')
                    saved_rule = current['rubric_version'] or json_rule
                    if (saved_rule != profile.version
                            or (json_rule and current['rubric_version'] and json_rule != current['rubric_version'])):
                        raise RegradeNoLongerEligible('rule_version_unavailable')
                original = _dict(current)
                conn.commit()
                from grading_budget import Budget, bounded_grading
                budget = Budget(max_requests=3)
                if controlled:
                    with bounded_grading(budget):
                        analysis = evaluate_routed_call(QAEngine(), transcript, metadata)
                    analysis['recovery_budget'] = vars(budget)
                else:
                    analysis = evaluate_routed_call(QAEngine(), transcript, metadata)
                _validate_replacement(analysis)
                if (controlled and analysis.get('rubric_version') is None
                        and analysis['overall_status'] in {'NON_GRADABLE', 'HANGUP', 'REVIEW_REQUIRED'}
                        and not analysis.get('criteria')):
                    # Deterministic early exits do not evaluate rubric criteria.
                    # Preserve the profile already verified before the call and
                    # state its origin explicitly instead of inventing a model grade.
                    analysis['rubric_version'] = saved_rule
                    analysis['calibration_version'] = saved_rule
                    analysis['recovery_rule_version_source'] = 'preflight_verified_profile_for_terminal_result'
                if controlled and analysis.get('rubric_version') != saved_rule:
                    raise RegradeNoLongerEligible('replacement_rule_version_changed')
                if controlled and analysis['overall_status'] in {'PASS', 'FAIL', 'PARTIAL_PASS'}:
                    expected_ids = {c.criterion_id for c in profile.criteria}
                    actual_ids = [c.get('criterion_id') for c in analysis.get('criteria', [])]
                    if len(actual_ids) != len(expected_ids) or set(actual_ids) != expected_ids:
                        raise InvalidRegradeResult('incomplete_criterion_coverage')
                heartbeat.stop()
                if heartbeat.is_ownership_lost.is_set():
                    raise RegradeNoLongerEligible('lease_lost')
                lock = ' FOR UPDATE' if conn.backend == 'postgres' else ''
                if conn.backend != 'postgres':
                    conn.execute('BEGIN IMMEDIATE')
                group_after = conn.execute('SELECT group_status,grading_token,updated_at FROM CallGroups WHERE call_group_id=?' + lock, (row['call_group_id'],)).fetchone()
                current = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?' + lock, (row['evaluation_id'],)).fetchone()
                owned = conn.execute('SELECT claim_token FROM RegradeClaims WHERE call_group_id=? AND claim_token=?' + lock, (row['call_group_id'], group_token)).fetchone()
                item_owned = conn.execute('SELECT item_id FROM RegradeItems WHERE item_id=? AND lease_token=? AND status=?' + lock, (row['item_id'], item_token, 'processing')).fetchone()
                source_after = _source_fingerprint(conn, row['call_group_id'], lock=True)
                if (not owned or not item_owned or current is None or manual(dict(current))
                        or evaluation_fingerprint(current) != evaluation_fingerprint(original)
                        or source_after != source_before
                        or group_after is None or dict(group_after) != dict(group_before)):
                    raise RegradeNoLongerEligible('source_or_decision_changed')
                conn.execute(
                    """INSERT INTO EvaluationGradeHistory(evaluation_id,call_uuid,grading_version,
                       snapshot_json,replaced_at,regrade_job_id) VALUES(?,?,?,?,?,?)""",
                    (row["evaluation_id"], row["call_uuid"], original["grading_version"], json.dumps(original, default=str), utc_now(), job["job_id"]),
                )
                analysis["grading_version"] = job["grading_version"]
                if controlled:
                    analysis['recovery_source_sha256'] = source_before
                save_evaluation(conn, row["call_uuid"], metadata, transcript, analysis)
                saved_grade = conn.execute('SELECT grading_json FROM CallEvaluations WHERE evaluation_id=?', (row['evaluation_id'],)).fetchone()[0]
                final = analysis.get("overall_status")
                item_status = "review_required" if final == "REVIEW_REQUIRED" else "completed"
                conn.execute(
                    """UPDATE CallEvaluations SET grading_version=?,regraded_at=?,regrade_status=?,regrade_error=NULL
                       WHERE evaluation_id=?""", (job["grading_version"], utc_now(), item_status, row["evaluation_id"]),
                )
                conn.execute(
                    """UPDATE RegradeItems SET status=?,calibration_used=?,calibration_version=?,
                       transcription_model=?,grading_model=?,final_score=?,final_result=?,completed_at=?,updated_at=?,result_grading_sha256=? WHERE item_id=? AND lease_token=?""",
                    (item_status, analysis.get("program"), analysis.get("calibration_version"),
                     metadata.get("transcription_model"), analysis.get("model_name"), analysis.get("score"),
                     final, utc_now(), utc_now(), digest(saved_grade), row["item_id"], item_token),
                )
                if controlled:
                    saved_row = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?',
                                             (row['evaluation_id'],)).fetchone()
                    conn.execute('UPDATE RegradeItems SET result_evaluation_sha256=? WHERE item_id=? AND lease_token=?',
                                 (evaluation_fingerprint(saved_row), row['item_id'], item_token))
                if controlled:
                    _record_attempt(conn, row, job['job_id'], item_token, now,
                                    time.monotonic()-clock_started, budget)
                conn.commit()
                stats[item_status] += 1
            except RegradeNoLongerEligible as exc:
                conn.rollback()
                conn.execute("UPDATE RegradeItems SET status='skipped',error=?,completed_at=?,updated_at=? WHERE item_id=? AND lease_token=?", (str(exc), utc_now(), utc_now(), row['item_id'], item_token))
                if controlled:
                    _record_attempt(conn, row, job['job_id'], item_token, now,
                                    time.monotonic()-clock_started, budget)
                conn.commit()
                stats['skipped'] += 1
            except Exception as exc:
                from provider_reliability import retryable_provider_error, classify_provider_error, provider_retry_delay
                retry = controlled and retryable_provider_error(exc) and row['attempts'] + 1 < 2
                error = classify_provider_error(exc)
                if error == 'provider_error':
                    error = exc.code if isinstance(exc, InvalidRegradeResult) else type(exc).__name__
                next_attempt = (datetime.now(timezone.utc) + timedelta(
                    seconds=provider_retry_delay(exc, row['attempts']+1))).isoformat() if retry else None
                conn.rollback()
                state = 'retryable_error' if retry else 'failed'
                conn.execute("UPDATE RegradeItems SET status=?,error=?,completed_at=?,updated_at=?,next_attempt_at=? WHERE item_id=? AND lease_token=?", (state, error, None if retry else utc_now(), utc_now(), next_attempt, row["item_id"], item_token))
                conn.execute("UPDATE CallEvaluations SET regrade_status=?,regrade_error=? WHERE evaluation_id=? AND COALESCE(decision_source,'automatic')<>'manual' AND COALESCE(reviewed,0)=0 AND COALESCE(review_status,'')<>'reviewed' AND EXISTS (SELECT 1 FROM RegradeItems WHERE item_id=? AND lease_token=?)", (state, error, row["evaluation_id"], row['item_id'], item_token))
                if controlled and error == 'provider_quota_exhausted':
                    conn.execute("UPDATE RegradeJobs SET status='paused',updated_at=? WHERE job_id=? AND status='running'",
                                 (utc_now(), job['job_id']))
                if controlled:
                    _record_attempt(conn, row, job['job_id'], item_token, now,
                                    time.monotonic()-clock_started, budget)
                conn.commit()
                stats[state] = stats.get(state, 0) + 1
            finally:
                if heartbeat is not None:
                    heartbeat.stop()
                if group_token is not None:
                    release_regrade(conn, row['call_group_id'], group_token)
        remaining = conn.execute("SELECT COUNT(*) FROM RegradeItems WHERE job_id=? AND status IN ('queued','processing','retryable_error')", (job["job_id"],)).fetchone()[0]
        if not remaining:
            conn.execute("UPDATE RegradeJobs SET status='completed',completed_at=?,updated_at=? WHERE job_id=? AND status='running'", (utc_now(), utc_now(), job["job_id"]))
            conn.commit()
        return stats
    finally:
        if job_heartbeat is not None:
            job_heartbeat.stop()
        if job_token is not None:
            release_regrade(conn, job_key, job_token)
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--limit", type=int, default=1)
    args = parser.parse_args()
    while True:
        report = process_regrade_batch(max(1, args.limit))
        print(json.dumps(report), flush=True)
        if not args.continuous:
            break
        current = job_status()
        if current.get("status") not in {"running", "paused"}:
            break
        time.sleep(1 if report["selected"] else 5)
