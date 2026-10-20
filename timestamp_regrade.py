"""Safe, resumable timestamp-evidence regrading jobs."""
from __future__ import annotations

import json
import argparse
import time
from datetime import datetime, timedelta, timezone

from db import get_connection, save_evaluation, utc_now
from engine import QAEngine
from ingestion.call_grouping import combined_group_transcript
from ingestion.worker import evaluate_routed_call

GRADING_VERSION = "timestamp-evidence-v1"
DEBT_RANGE_GRADING_VERSION = "debt-range-timeline-v3"


def _dict(row) -> dict:
    return row.as_dict() if hasattr(row, "as_dict") else dict(row)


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
        job = conn.execute("SELECT status FROM RegradeJobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise LookupError("Regrade job not found")
        if action == "stop":
            if job["status"] not in {"running", "paused", "stopped"}:
                raise ValueError(f"Cannot stop a {job['status']} regrade job")
            now = utc_now()
            conn.execute("UPDATE RegradeItems SET status='cancelled',completed_at=?,updated_at=? WHERE job_id=? AND status='queued'", (now, now, job_id))
            conn.execute("UPDATE RegradeJobs SET status='stopped',completed_at=?,updated_at=? WHERE job_id=?", (now, now, job_id))
            conn.commit()
            return {"job_id": job_id, "status": "stopped"}
        if job["status"] == "stopped":
            raise ValueError("Stopped jobs cannot be resumed or retried. Start a new regrade instead.")
        if action == "retry_failed":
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
        done = sum(result["counts"].get(value, 0) for value in ("completed", "skipped", "failed", "review_required"))
        result["progress_percentage"] = round(done / result["eligible_recordings"] * 100, 1) if result["eligible_recordings"] else 0
        return result
    finally:
        conn.close()


def process_regrade_batch(limit: int = 1, *, job_id: int | None = None) -> dict:
    conn = get_connection()
    stats = {"selected": 0, "completed": 0, "failed": 0, "review_required": 0, "skipped": 0}
    try:
        stale = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
        conn.execute("UPDATE RegradeItems SET status='queued',error='Recovered interrupted regrade lease',updated_at=? WHERE status='processing' AND updated_at<? AND (?=0 OR job_id=?) AND EXISTS (SELECT 1 FROM RegradeJobs j WHERE j.job_id=RegradeItems.job_id AND j.status IN ('running','paused'))", (utc_now(), stale, job_id or 0, job_id or 0))
        conn.commit()
        job = conn.execute("SELECT * FROM RegradeJobs WHERE status='running' AND (?=0 OR job_id=?) ORDER BY job_id LIMIT 1", (job_id or 0, job_id or 0)).fetchone()
        if not job:
            return stats
        rows = conn.execute(
            """SELECT i.*,e.* FROM RegradeItems i JOIN CallEvaluations e ON e.evaluation_id=i.evaluation_id
               WHERE i.job_id=? AND i.status='queued' ORDER BY i.item_id LIMIT ?""",
            (job["job_id"], max(1, int(limit))),
        ).fetchall()
        stats["selected"] = len(rows)
        for row in rows:
            now = utc_now()
            claimed = conn.execute("UPDATE RegradeItems SET status='processing',attempts=attempts+1,started_at=?,updated_at=? WHERE item_id=? AND status='queued' AND EXISTS (SELECT 1 FROM RegradeJobs j WHERE j.job_id=RegradeItems.job_id AND j.status='running')", (now, now, row["item_id"]))
            conn.commit()
            if claimed.rowcount != 1:
                continue
            try:
                recovery = None
                if job["grading_version"] in {"failed-call-recovery-v1", "failed-call-ringing-confirmed-v1"}:
                    from ingestion.failed_call_recovery import recover_call_recordings
                    recovery = recover_call_recordings(conn, row["call_group_id"], ringing_confirmed=job["grading_version"] == "failed-call-ringing-confirmed-v1")
                transcript, _, metadata = combined_group_transcript(conn, row["call_group_id"])
                ringing_only = bool(recovery and recovery.get("ringing_only"))
                if not ringing_only and not metadata.get("timestamp_segments"):
                    raise RuntimeError("No stored Whisper segment timestamps are available; retranscription is required")
                snapshot = _dict(row)
                conn.execute(
                    """INSERT INTO EvaluationGradeHistory(evaluation_id,call_uuid,grading_version,
                       snapshot_json,replaced_at,regrade_job_id) VALUES(?,?,?,?,?,?)""",
                    (row["evaluation_id"], row["call_uuid"], row["grading_version"], json.dumps(snapshot, default=str), utc_now(), job["job_id"]),
                )
                if ringing_only:
                    from ingestion.ringback import ringing_only_result
                    analysis = ringing_only_result()
                else:
                    analysis = evaluate_routed_call(QAEngine(), transcript, metadata)
                analysis["grading_version"] = job["grading_version"]
                save_evaluation(conn, row["call_uuid"], metadata, transcript, analysis)
                final = analysis.get("overall_status")
                item_status = "review_required" if final == "REVIEW_REQUIRED" else "completed"
                conn.execute(
                    """UPDATE CallEvaluations SET grading_version=?,regraded_at=?,regrade_status=?,regrade_error=NULL
                       WHERE evaluation_id=?""", (job["grading_version"], utc_now(), item_status, row["evaluation_id"]),
                )
                conn.execute(
                    """UPDATE RegradeItems SET status=?,calibration_used=?,calibration_version=?,
                       transcription_model=?,grading_model=?,final_score=?,final_result=?,completed_at=?,updated_at=? WHERE item_id=?""",
                    (item_status, analysis.get("program"), analysis.get("calibration_version"),
                     metadata.get("transcription_model"), analysis.get("model_name"), analysis.get("score"),
                     final, utc_now(), utc_now(), row["item_id"]),
                )
                conn.commit()
                stats[item_status] += 1
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc)[:500]}"
                conn.rollback()
                conn.execute("UPDATE RegradeItems SET status='failed',error=?,completed_at=?,updated_at=? WHERE item_id=?", (error, utc_now(), utc_now(), row["item_id"]))
                conn.execute("UPDATE CallEvaluations SET regrade_status='failed',regrade_error=? WHERE evaluation_id=?", (error, row["evaluation_id"]))
                conn.commit()
                stats["failed"] += 1
        remaining = conn.execute("SELECT COUNT(*) FROM RegradeItems WHERE job_id=? AND status IN ('queued','processing')", (job["job_id"],)).fetchone()[0]
        if not remaining:
            conn.execute("UPDATE RegradeJobs SET status='completed',completed_at=?,updated_at=? WHERE job_id=? AND status='running'", (utc_now(), utc_now(), job["job_id"]))
            conn.commit()
        return stats
    finally:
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
