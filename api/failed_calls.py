"""Failed grading recovery through the existing auditable regrade queue."""
import os

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from db import get_connection, utc_now
from timestamp_regrade import process_regrade_batch
from ingestion.failed_call_recovery import RECOVERY_GRADING_VERSION as GRADING_VERSION
from ingestion.failed_call_recovery import RINGING_CONFIRMED_VERSION


FAILED = """COALESCE(e.decision_source,'automatic') <> 'manual'
 AND UPPER(COALESCE(e.final_result,e.overall_status,'')) NOT IN ('PASS','FAIL','NON_GRADABLE','HANGUP')
 AND (TRIM(COALESCE(e.processing_error,'')) <> ''
      OR LOWER(COALESCE(e.grading_status,'')) IN ('failed','error','processing_error')
      OR e.regrade_status='failed')"""


def row_dict(row):
    return row.as_dict() if hasattr(row, "as_dict") else dict(row)


def failed_calls_page(limit=25, offset=0):
    conn = get_connection()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM CallEvaluations e WHERE {FAILED}").fetchone()[0]
        rows = conn.execute(f"""SELECT e.evaluation_id,e.agent_name,e.call_date,e.qa_score,
          e.processing_error,e.regrade_error,e.grading_status,
          (SELECT i.status FROM RegradeItems i WHERE i.evaluation_id=e.evaluation_id ORDER BY i.item_id DESC LIMIT 1) AS retry_status,
          (SELECT i.error FROM RegradeItems i WHERE i.evaluation_id=e.evaluation_id ORDER BY i.item_id DESC LIMIT 1) AS retry_error
          FROM CallEvaluations e WHERE {FAILED}
          ORDER BY e.evaluation_id DESC LIMIT ? OFFSET ?""", (limit, offset)).fetchall()
        return {"items": [row_dict(row) for row in rows], "total": total}
    finally:
        conn.close()


def queue_failed_call(evaluation_id, *, ringing_only_confirmed=False):
    conn = get_connection()
    try:
        # Serialize against other regrade starts, then recheck eligibility.
        if getattr(conn, "backend", "sqlite") == "postgres":
            conn.execute("SELECT pg_advisory_xact_lock(48291038)")
        else:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(f"SELECT e.* FROM CallEvaluations e WHERE e.evaluation_id=? AND {FAILED}", (evaluation_id,)).fetchone()
        if row is None:
            raise HTTPException(409, "This call is no longer a failed grading call. Refresh the list.")
        active = conn.execute("""SELECT i.job_id,i.status,j.status AS job_status FROM RegradeItems i
          JOIN RegradeJobs j ON j.job_id=i.job_id WHERE i.evaluation_id=?
          AND i.status IN ('queued','processing') AND j.status IN ('running','paused')""", (evaluation_id,)).fetchone()
        if active:
            if active["job_status"] == "paused":
                raise HTTPException(409, "This call belongs to a paused regrade job. Resume or stop that job before retrying.")
            return {"job_id": active["job_id"], "status": active["status"], "already_queued": True}
        recording = conn.execute("""SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id=?
          AND UPPER(COALESCE(raw_disposition,''))='XFER' LIMIT 1""", (row["call_group_id"],)).fetchone()
        if not recording or str(row["calibration_program"] or row["detected_loan_type"] or "").upper() == "IDR":
            raise HTTPException(409, "This call is outside the supported XFER regrade scope.")
        now = utc_now()
        version = RINGING_CONFIRMED_VERSION if ringing_only_confirmed else GRADING_VERSION
        cursor = conn.execute("""INSERT INTO RegradeJobs(grading_version,status,batch_size,total_recordings,
          eligible_recordings,created_at,started_at,updated_at) VALUES(?,'running',1,1,1,?,?,?) RETURNING job_id""",
          (version, now, now, now))
        job_id = cursor.fetchone()[0]
        conn.execute("""INSERT INTO RegradeItems(job_id,evaluation_id,status,previous_grading_version,new_grading_version,updated_at)
          VALUES(?,?,'queued',?,?,?)""", (job_id, evaluation_id, row["grading_version"], version, now))
        conn.commit()
        return {"job_id": job_id, "status": "queued", "already_queued": False}
    finally:
        conn.close()


def create_failed_calls_router(viewer):
    router = APIRouter(prefix="/api/v1/failed-calls")

    @router.get("")
    def listing(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0), _viewer: str = Depends(viewer)):
        enabled = os.getenv("FAILED_CALLS_REGRADING_ENABLED", "false").lower() in {"true", "1", "yes"}
        return {**failed_calls_page(limit, offset), "writes_enabled": enabled,
                "reason": "" if enabled else "Regrading is disabled on this service."}

    @router.post("/{evaluation_id}/regrade", dependencies=[Depends(viewer)])
    def regrade(evaluation_id: int, background: BackgroundTasks, ringing_only_confirmed: bool = Query(False)):
        if os.getenv("FAILED_CALLS_REGRADING_ENABLED", "false").lower() not in {"true", "1", "yes"}:
            raise HTTPException(403, "Failed-call regrading is disabled on this service.")
        result = queue_failed_call(evaluation_id, ringing_only_confirmed=ringing_only_confirmed)
        if result["status"] == "queued":
            # Only the explicitly selected job runs; no ingestion or queue-wide
            # worker is started. Existing atomic item claims prevent duplicates.
            background.add_task(process_regrade_batch, 1, job_id=result["job_id"])
        return result

    @router.get("/{evaluation_id}/regrade/{job_id}", dependencies=[Depends(viewer)])
    def progress(evaluation_id: int, job_id: int):
        conn = get_connection()
        try:
            row = conn.execute("""SELECT i.status,i.error,i.final_result,e.processing_error,e.non_gradable_reason_detail FROM RegradeItems i
              JOIN CallEvaluations e ON e.evaluation_id=i.evaluation_id
              WHERE i.evaluation_id=? AND i.job_id=?""", (evaluation_id, job_id)).fetchone()
            if row is None:
                raise HTTPException(404, "Regrade attempt not found")
            result = row_dict(row)
            processing_error = result.pop("processing_error")
            if result["status"] in {"completed", "review_required"} and processing_error:
                result.update(status="failed", error=processing_error)
            return result
        finally:
            conn.close()

    return router
