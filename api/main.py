"""FastAPI service for calls, evaluations, reviews, and pipeline health."""
from __future__ import annotations

import json
import secrets
import uuid
from pathlib import Path

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config import (
    API_KEY, FRONTEND_ORIGIN, INGEST_DIR, MAX_UPLOAD_MB, QA_SESSION_SECRET,
    QA_SESSION_TTL_SECONDS,
)
from db import (
    enqueue_local_recording, fetch_rows, get_connection, init_db, override_non_idr_classification,
    override_non_idr_hangup, override_non_idr_outcome,
    submit_review,
)
from file_parser import parse_filename
from security import (
    create_session_token, dashboard_credentials, mask_phone,
    verify_password, verify_session_token,
)


app = FastAPI(title="AI QA Report API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def prevent_stale_frontend_shell(request: Request, call_next):
    """Never let browsers retain the old Streamlit or React HTML shell."""
    response = await call_next(request)
    if request.url.path == "/" or response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_AUDIO_SUFFIXES = {".mp3", ".wav"}


def require_api_key(
    x_api_key: str = Header(default=""),
    qa_session: str = Cookie(default=""),
):
    if API_KEY and x_api_key and secrets.compare_digest(x_api_key, API_KEY):
        return "service"
    username = verify_session_token(qa_session, QA_SESSION_SECRET)
    if username:
        return username
    raise HTTPException(status_code=401, detail="Authentication required")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=500)


class ReviewRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)
    action: str
    notes: str = Field(min_length=1, max_length=2000)
    new_score: int | None = Field(default=None, ge=0, le=100)


class NonIDROverrideRequest(BaseModel):
    program: str
    reason: str = Field(min_length=1, max_length=2000)
    reviewer: str = Field(min_length=1, max_length=100)


class NonIDRHangupOverrideRequest(BaseModel):
    call_end_reason: str
    hangup_party: str = "UNKNOWN"
    reason: str = Field(min_length=1, max_length=2000)
    reviewer: str = Field(min_length=1, max_length=100)


class NonIDROutcomeOverrideRequest(BaseModel):
    qa_outcome: str
    non_gradable_reason: str | None = None
    reason: str = Field(min_length=1, max_length=2000)
    reviewer: str = Field(min_length=1, max_length=100)


@app.post("/api/v1/auth/login")
def login(request: LoginRequest, response: Response):
    expected_user, password_hash = dashboard_credentials()
    if not QA_SESSION_SECRET or not password_hash:
        raise HTTPException(status_code=503, detail="Dashboard authentication is not configured")
    valid_user = secrets.compare_digest(request.username, expected_user)
    if not valid_user or not verify_password(request.password, password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = create_session_token(expected_user, QA_SESSION_SECRET, QA_SESSION_TTL_SECONDS)
    response.set_cookie(
        "qa_session", token, httponly=True, secure=FRONTEND_ORIGIN.startswith("https://"),
        samesite="strict", max_age=QA_SESSION_TTL_SECONDS, path="/",
    )
    return {"username": expected_user}


@app.post("/api/v1/auth/logout")
def logout(response: Response):
    response.delete_cookie("qa_session", path="/")
    return {"status": "signed_out"}


@app.get("/api/v1/auth/me")
def current_user(username: str = Depends(require_api_key)):
    return {"username": username}


@app.on_event("startup")
def startup():
    init_db()


@app.get("/health")
def health():
    try:
        fetch_rows("SELECT 1 AS ready")
        return {"status": "ok", "database": "ok"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.get("/api/v1/metrics", dependencies=[Depends(require_api_key)])
def metrics():
    ingestion = fetch_rows(
        "SELECT status, COUNT(*) AS count FROM IngestedRecordings GROUP BY status"
    )
    evaluation = fetch_rows(
        """SELECT COUNT(*) AS total,
           AVG(CASE WHEN COALESCE(n.excluded_from_agent_score,0)=1
                    THEN NULL ELSE e.qa_score END) AS average_score,
           SUM(CASE WHEN e.review_status='needs_review' THEN 1 ELSE 0 END) AS needs_review,
           SUM(CASE WHEN e.conversion_status='converted' THEN 1 ELSE 0 END) AS converted
           FROM CallEvaluations e LEFT JOIN NonIDRScriptEvaluations n
             ON n.call_group_id=e.call_group_id"""
    )
    return {"ingestion": ingestion, "evaluations": evaluation[0] if evaluation else {}}


@app.get("/api/v1/ingestions", dependencies=[Depends(require_api_key)])
def ingestions(
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if status:
        rows = fetch_rows(
            """SELECT ingestion_id, source, filename, source_call_id,
               agent_username, loan_type_hint, status, attempts, last_error,
               discovered_at, updated_at FROM IngestedRecordings
               WHERE status=? ORDER BY discovered_at DESC LIMIT ? OFFSET ?""",
            (status, limit, offset),
        )
    else:
        rows = fetch_rows(
            """SELECT ingestion_id, source, filename, source_call_id,
               agent_username, loan_type_hint, status, attempts, last_error,
               discovered_at, updated_at FROM IngestedRecordings
               ORDER BY discovered_at DESC LIMIT ? OFFSET ?""",
            (limit, offset),
        )
    return {"items": rows, "limit": limit, "offset": offset}

# this should allow multiple recordings
@app.post("/api/v1/upload", dependencies=[Depends(require_api_key)])
async def upload_recording(
    files: list[UploadFile] = File(...),
    agent_name: str | None = Query(default=None, max_length=200),
    call_date: str | None = Query(default=None, max_length=40),
    duration: int | None = Query(default=None, ge=1, le=86400),
    hangup: str | None = Query(default=None, max_length=40),
    transfer_ext: str | None = Query(default=None, max_length=100),
):
    """
    Upload multiple already-segmented recordings in one request.

    Every uploaded file gets its own durable ingestion record, while files
    belonging to the same multipart call retain their parsed parent/segment
    information.
    """

    if not files:
        raise HTTPException(
            status_code=400,
            detail="No files were uploaded",
        )

    INGEST_DIR.mkdir(parents=True, exist_ok=True)

    # One ID identifies this browser upload batch.
    batch_id = f"upload-batch-{uuid.uuid4().hex}"

    results = []

    conn = get_connection()

    try:
        with destination.open("xb") as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"File exceeds the {MAX_UPLOAD_MB} MB upload limit")
                output.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty")

        parsed = parse_filename(safe_filename)
        metadata = {
            **parsed,
            "agent_name": agent_name or parsed.get("agent_name"),
            "call_date": call_date or parsed.get("call_date"),
            "duration": duration,
            "hangup": hangup,
            "transfer_ext": transfer_ext,
            "original_filename": safe_filename,
            "interaction_id": interaction_id or parsed.get("parent_call_id"),
            "segment_number": segment_number or parsed.get("segment_number"),
            "total_segments": total_segments or parsed.get("total_segments"),
        }
        conn = get_connection()
        try:
            enqueue_local_recording(
                conn, queue_id=queue_id, filename=safe_filename,
                local_path=destination, size=size, metadata=metadata,
            )
            ingestion_id = conn.execute(
                "SELECT ingestion_id FROM IngestedRecordings WHERE remote_path=?",
                (f"upload://{queue_id}",),
            ).fetchone()["ingestion_id"]
        finally:
            conn.close()
    except Exception:
        destination.unlink(missing_ok=True)
        raise
        for uploaded_file in files:
            safe_filename = Path(uploaded_file.filename or "").name
            suffix = Path(safe_filename).suffix.lower()

            if not safe_filename:
                raise HTTPException(
                    status_code=400,
                    detail="One uploaded file has no filename",
                )

            if suffix not in ALLOWED_AUDIO_SUFFIXES:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Unsupported file type: {safe_filename}. "
                        "Only MP3 and WAV files are supported."
                    ),
                )

            queue_id = uuid.uuid4().hex
            destination = INGEST_DIR / f"{queue_id}{suffix}"

            size = 0

            try:
                with destination.open("xb") as output:
                    while True:
                        chunk = await uploaded_file.read(1024 * 1024)

                        if not chunk:
                            break

                        size += len(chunk)

                        if size > MAX_UPLOAD_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail=(
                                    f"{safe_filename} exceeds the "
                                    f"{MAX_UPLOAD_MB} MB upload limit"
                                ),
                            )

                        output.write(chunk)

                if size == 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{safe_filename} is empty",
                    )

                parsed = parse_filename(safe_filename)

                metadata = {
                    **parsed,

                    # Explicit upload metadata overrides filename metadata.
                    "agent_name": (
                        agent_name
                        or parsed.get("agent_name")
                    ),
                    "call_date": (
                        call_date
                        or parsed.get("call_date")
                    ),
                    "duration": duration,
                    "hangup": hangup,
                    "transfer_ext": transfer_ext,

                    "original_filename": safe_filename,

                    # Same batch ID for every file uploaded together.
                    "interaction_id": batch_id,

                    # Preserve the values extracted from:
                    # "1 of 6", "2 of 6", etc.
                    "segment_number": parsed.get("segment_number"),
                    "total_segments": parsed.get("total_segments"),

                    "upload_batch_id": batch_id,
                }

                enqueue_local_recording(
                    conn,
                    queue_id=queue_id,
                    filename=safe_filename,
                    local_path=destination,
                    size=size,
                    metadata=metadata,
                )

                row = conn.execute(
                    """
                    SELECT ingestion_id
                    FROM IngestedRecordings
                    WHERE remote_path = ?
                    """,
                    (f"upload://{queue_id}",),
                ).fetchone()

                if row is None:
                    raise RuntimeError(
                        f"Database record was not created for {safe_filename}"
                    )

                results.append(
                    {
                        "ingestion_id": row["ingestion_id"],
                        "filename": safe_filename,
                        "size": size,
                        "segment_number": parsed.get("segment_number"),
                        "total_segments": parsed.get("total_segments"),
                        "parent_call_id": parsed.get("parent_call_id"),
                        "status": "queued",
                    }
                )

            except Exception:
                destination.unlink(missing_ok=True)
                raise

            finally:
                await uploaded_file.close()

    finally:
        conn.close()

    return {
        "status": "queued",
        "batch_id": batch_id,
        "file_count": len(results),
        "files": results,
    }


@app.get("/api/v1/calls", dependencies=[Depends(require_api_key)])
def calls(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    rows = fetch_rows(
        """SELECT e.evaluation_id, e.call_uuid, e.call_group_id, e.agent_name,
           e.lead_phone, e.call_date, e.duration_seconds, e.detected_loan_type,
           e.category,
           CASE WHEN n.qa_outcome='NOT_GRADABLE' THEN NULL
                ELSE e.qa_score END AS qa_score,
           e.review_status, e.call_timestamp,
           n.qa_outcome, n.non_gradable_reason, n.manual_review_required
           FROM CallEvaluations e LEFT JOIN NonIDRScriptEvaluations n
             ON n.call_group_id=e.call_group_id
           ORDER BY e.call_timestamp DESC LIMIT ? OFFSET ?""",
        (limit, offset),
    )
    for row in rows:
        row["lead_phone"] = mask_phone(row.get("lead_phone"))
    total = fetch_rows("SELECT COUNT(*) AS total FROM CallEvaluations")[0]["total"]
    return {"items": rows, "limit": limit, "offset": offset, "total": total}


@app.get("/api/v1/evaluations/{evaluation_id}", dependencies=[Depends(require_api_key)])
def evaluation(evaluation_id: int):
    rows = fetch_rows(
        """SELECT e.evaluation_id, e.call_uuid, e.call_group_id, e.agent_name,
           e.call_date, e.duration_seconds, e.detected_loan_type, e.category,
           CASE WHEN n.qa_outcome='NOT_GRADABLE' THEN NULL
                ELSE e.qa_score END AS qa_score,
           e.qa_feedback, e.qa_summary, e.grading_json, e.review_status,
           e.reviewed_by, e.reviewed_at, e.rubric_version, e.model_name,
           n.qa_outcome, n.non_gradable_reason
           FROM CallEvaluations e LEFT JOIN NonIDRScriptEvaluations n
             ON n.call_group_id=e.call_group_id
           WHERE e.evaluation_id=?""",
        (evaluation_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    result = rows[0]
    if result.get("grading_json"):
        try:
            visible_grading = json.loads(result["grading_json"])
            visible_grading["criteria"] = [
                item for item in (visible_grading.get("criteria") or [])
                if item.get("key") != "empathy"
            ]
            result["grading_json"] = json.dumps(visible_grading)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    if result.get("call_group_id"):
        result["recordings"] = fetch_rows(
            """SELECT r.ingestion_id, r.record_id, r.filename, r.call_started_at,
                      r.call_ended_at, r.transcription_provider,
                      r.transcription_model, r.transcription_segments_json,
                      r.transcription_language, r.transcription_fallback_used,
                      m.segment_order
               FROM CallGroupRecordings m JOIN IngestedRecordings r
                 ON r.ingestion_id=m.ingestion_id
               WHERE m.call_group_id=? ORDER BY m.segment_order, r.ingestion_id""",
            (result["call_group_id"],),
        )
    else:
        result["recordings"] = []
    return result


@app.get(
    "/api/v1/evaluations/{evaluation_id}/transcript",
    dependencies=[Depends(require_api_key)],
)
def evaluation_transcript(evaluation_id: int):
    rows = fetch_rows(
        "SELECT call_uuid, transcription_text FROM CallEvaluations WHERE evaluation_id=?",
        (evaluation_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    transcript = rows[0].get("transcription_text") or ""
    if not transcript.strip():
        raise HTTPException(status_code=404, detail="Transcript is unavailable")
    filename = f"{rows[0].get('call_uuid') or evaluation_id}-transcript.txt"
    return PlainTextResponse(
        transcript,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get(
    "/api/v1/recordings/{ingestion_id}/audio",
    dependencies=[Depends(require_api_key)],
)
def recording_audio(ingestion_id: int):
    rows = fetch_rows(
        "SELECT local_path, filename FROM IngestedRecordings WHERE ingestion_id=?",
        (ingestion_id,),
    )
    if not rows or not rows[0].get("local_path"):
        raise HTTPException(status_code=404, detail="Recording not found")
    path = Path(rows[0]["local_path"]).resolve()
    allowed_root = Path(INGEST_DIR).resolve()
    if path != allowed_root and allowed_root not in path.parents:
        raise HTTPException(status_code=403, detail="Recording path is outside the audio store")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Recording file is unavailable")
    return FileResponse(path, filename=rows[0].get("filename") or path.name)


@app.post("/api/v1/evaluations/{evaluation_id}/review", dependencies=[Depends(require_api_key)])
def review(evaluation_id: int, request: ReviewRequest):
    conn = get_connection()
    try:
        submit_review(
            conn, evaluation_id, request.reviewer, request.action,
            request.notes, request.new_score,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()
    return {"status": "recorded", "evaluation_id": evaluation_id}


@app.get("/api/v1/non-idr-shadow", dependencies=[Depends(require_api_key)])
def non_idr_shadow(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    rows = fetch_rows(
        """SELECT call_group_id, detected_program, primary_program,
                  program_confidence, classification_status,
                  classification_method, transition_detected, script_version,
                  CASE WHEN qa_outcome='NOT_GRADABLE' THEN NULL
                       ELSE shadow_score END AS shadow_score,
                  CASE WHEN qa_outcome='NOT_GRADABLE' THEN NULL
                       ELSE official_score END AS official_score,
                  manual_override,
                  override_reason, reviewed_by, reviewed_at,
                  call_end_reason, hangup_detected, hangup_party,
                  hangup_confidence, hangup_evidence,
                  last_completed_script_step, call_duration_seconds,
                  agent_termination_flag, hangup_manual_override,
                  hangup_override_reason, hangup_reviewed_by,
                  hangup_reviewed_at, qa_outcome, non_gradable_reason,
                  gradable, termination_stage, termination_confidence,
                  termination_evidence, duration_seconds,
                  excluded_from_agent_score, manual_review_required,
                  outcome_manual_override, outcome_override_reason,
                  outcome_reviewed_by, outcome_reviewed_at, updated_at
           FROM NonIDRScriptEvaluations ORDER BY updated_at DESC LIMIT ? OFFSET ?""",
        (limit, offset),
    )
    return {"items": rows, "limit": limit, "offset": offset}


@app.post(
    "/api/v1/non-idr-shadow/{call_group_id}/override",
    dependencies=[Depends(require_api_key)],
)
def non_idr_override(call_group_id: str, request: NonIDROverrideRequest):
    conn = get_connection()
    try:
        override_non_idr_classification(
            conn, call_group_id, request.program, request.reason, request.reviewer
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()
    return {"status": "recorded", "call_group_id": call_group_id}


@app.post(
    "/api/v1/non-idr-shadow/{call_group_id}/hangup-override",
    dependencies=[Depends(require_api_key)],
)
def non_idr_hangup_override(
    call_group_id: str, request: NonIDRHangupOverrideRequest
):
    conn = get_connection()
    try:
        override_non_idr_hangup(
            conn, call_group_id, request.call_end_reason, request.hangup_party,
            request.reason, request.reviewer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()
    return {"status": "recorded", "call_group_id": call_group_id}


@app.post(
    "/api/v1/non-idr-shadow/{call_group_id}/outcome-override",
    dependencies=[Depends(require_api_key)],
)
def non_idr_outcome_override(
    call_group_id: str, request: NonIDROutcomeOverrideRequest
):
    conn = get_connection()
    try:
        override_non_idr_outcome(
            conn, call_group_id, request.qa_outcome,
            request.non_gradable_reason, request.reason, request.reviewer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()
    return {"status": "recorded", "call_group_id": call_group_id}


# Keep this mount last so the API routes above take precedence. This lets the
# production React build and API run from one origin without a separate proxy.
frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
