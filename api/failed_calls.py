"""Failed grading recovery through the existing auditable regrade queue."""
import os

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from db import get_connection, utc_now
from ingestion.call_grouping import combined_group_transcript
from timestamp_regrade import GRADING_VERSION, process_regrade_batch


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
        rows = conn.execute(f"""SELECT e.evaluation_id,e.agent_name,e.call_date,
          e.processing_error,e.regrade_error,e.grading_status,
          (SELECT i.status FROM RegradeItems i WHERE i.evaluation_id=e.evaluation_id ORDER BY i.item_id DESC LIMIT 1) AS retry_status,
          (SELECT i.error FROM RegradeItems i WHERE i.evaluation_id=e.evaluation_id ORDER BY i.item_id DESC LIMIT 1) AS retry_error
          FROM CallEvaluations e WHERE {FAILED}
          ORDER BY e.evaluation_id DESC LIMIT ? OFFSET ?""", (limit, offset)).fetchall()
        return {"items": [row_dict(row) for row in rows], "total": total}
    finally:
        conn.close()


def queue_failed_call(evaluation_id):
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
        if conn.execute("SELECT job_id FROM RegradeJobs WHERE status IN ('running','paused') LIMIT 1").fetchone():
            raise HTTPException(409, "Another regrade job is active. Finish or stop it before retrying this call.")
        recording = conn.execute("""SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id=?
          AND UPPER(COALESCE(raw_disposition,''))='XFER' LIMIT 1""", (row["call_group_id"],)).fetchone()
        if not recording or str(row["calibration_program"] or row["detected_loan_type"] or "").upper() == "IDR":
            raise HTTPException(409, "This call is outside the supported XFER regrade scope.")
        transcript, _, metadata = combined_group_transcript(conn, row["call_group_id"])
        if not transcript.strip() or not metadata.get("timestamp_segments"):
            raise HTTPException(409, "A stored transcript with timestamps is required. Recover transcription before regrading.")
        if str(metadata.get("source_program", "")).upper() == "IDR":
            raise HTTPException(409, "IDR regrading is not enabled.")
        now = utc_now()
        cursor = conn.execute("""INSERT INTO RegradeJobs(grading_version,status,batch_size,total_recordings,
          eligible_recordings,created_at,started_at,updated_at) VALUES(?,'running',1,1,1,?,?,?) RETURNING job_id""",
          (GRADING_VERSION, now, now, now))
        job_id = cursor.fetchone()[0]
        conn.execute("""INSERT INTO RegradeItems(job_id,evaluation_id,status,previous_grading_version,new_grading_version,updated_at)
          VALUES(?,?,'queued',?,?,?)""", (job_id, evaluation_id, row["grading_version"], GRADING_VERSION, now))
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
    def regrade(evaluation_id: int, background: BackgroundTasks):
        if os.getenv("FAILED_CALLS_REGRADING_ENABLED", "false").lower() not in {"true", "1", "yes"}:
            raise HTTPException(403, "Failed-call regrading is disabled on this service.")
        result = queue_failed_call(evaluation_id)
        if result["status"] == "queued":
            # Only the explicitly selected job runs; no ingestion or queue-wide
            # worker is started. Existing atomic item claims prevent duplicates.
            background.add_task(process_regrade_batch, 1, job_id=result["job_id"])
        return result

    @router.get("/{evaluation_id}/regrade/{job_id}", dependencies=[Depends(viewer)])
    def progress(evaluation_id: int, job_id: int):
        conn = get_connection()
        try:
            row = conn.execute("""SELECT i.status,i.error,i.final_result,e.processing_error FROM RegradeItems i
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
