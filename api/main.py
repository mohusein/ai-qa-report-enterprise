"""FastAPI service for calls, evaluations, reviews, and pipeline health."""
from __future__ import annotations

import json
import hashlib
import csv
import io
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from config import DIALER_SERVERS
from ingestion.sftp_connector import SFTPRecordingConnector
from ingestion.vicidial_connector import VicidialRecordingConnector

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from transcript_segments import canonicalize_segments
from pydantic import BaseModel, Field

from config import (
    ALLOW_LAST_FOUR_PHONE_SEARCH, ALLOW_MANUAL_UPLOAD, API_KEY, AUDIO_TOKEN_TTL_SECONDS,
    DASHBOARD_AUTH_ENABLED, FRONTEND_ORIGIN,
    INGEST_DIR, INTERNAL_ANONYMOUS_REVIEW_ENABLED, MAX_UPLOAD_MB, QA_SESSION_SECRET, QA_SESSION_TTL_SECONDS,
    VICIDIAL_SOURCE_ROUTES, QA_REVIEWERS,
)
from db import enqueue_local_recording, fetch_rows, get_connection, init_db, submit_review
from file_parser import parse_filename
from security import (
    create_audio_token, create_session_token, dashboard_credentials, mask_phone,
    verify_audio_token, verify_password, verify_session_token,
)
from transcription import (
    RemoteWhisperTranscriptionProvider, WhisperServiceError,
    WhisperServiceUnavailable,
)
from vicidial_db_sync import read_health, sync_all
from timestamp_regrade import create_regrade_job, job_status, set_job_status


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


def require_dashboard_access(
    x_api_key: str = Header(default=""),
    qa_session: str = Cookie(default=""),
):
    """Allow internal read-only dashboard access when explicitly configured."""
    if not DASHBOARD_AUTH_ENABLED:
        username = verify_session_token(qa_session, QA_SESSION_SECRET)
        return username or "anonymous"
    return require_api_key(x_api_key=x_api_key, qa_session=qa_session)


def require_audio_access(
    ingestion_id: int,
    token: str = Query(default="", max_length=256),
    x_api_key: str = Header(default=""),
    qa_session: str = Cookie(default=""),
):
    """Authorize a trusted service/session or a short-lived recording token."""
    if API_KEY and x_api_key and secrets.compare_digest(x_api_key, API_KEY):
        return "service"
    username = verify_session_token(qa_session, QA_SESSION_SECRET)
    if username:
        return username
    if verify_audio_token(token, ingestion_id, QA_SESSION_SECRET):
        return "signed_audio"
    raise HTTPException(status_code=401, detail="Recording authorization required")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=500)


class ReviewRequest(BaseModel):
    decision: str = Field(min_length=4, max_length=4)
    reason: str = Field(min_length=3, max_length=2000)
    reviewer_name: str | None = Field(default=None, min_length=2, max_length=100)


def can_review(username: str) -> bool:
    dashboard_user, _ = dashboard_credentials()
    allowed = {dashboard_user.casefold(), *(name.casefold() for name in QA_REVIEWERS)}
    return bool(username) and username.casefold() in allowed


def require_reviewer(qa_session: str = Cookie(default="")) -> str:
    username = verify_session_token(qa_session, QA_SESSION_SECRET)
    if not username:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not can_review(username):
        raise HTTPException(status_code=403, detail="Reviewer permission required")
    return username


def review_access(qa_session: str = Cookie(default="")) -> dict:
    """Authorize either a verified reviewer session or explicit internal review mode."""
    username = verify_session_token(qa_session, QA_SESSION_SECRET)
    if username:
        if not can_review(username):
            raise HTTPException(status_code=403, detail="Reviewer permission required")
        return {"mode": "authenticated", "reviewer": username, "identity_verified": True}
    if not DASHBOARD_AUTH_ENABLED and INTERNAL_ANONYMOUS_REVIEW_ENABLED:
        return {"mode": "internal_anonymous", "reviewer": None, "identity_verified": False}
    raise HTTPException(status_code=401, detail="Authentication required")


class RetryRequest(BaseModel):
    reason: str = Field(default="Manual retry from operations dashboard", max_length=500)


class RegradeStartRequest(BaseModel):
    batch_size: int = Field(default=10, ge=1, le=100)
    sample: bool = True
    program: str | None = Field(default=None, max_length=20)


class RegradeActionRequest(BaseModel):
    action: str


class ConnectorSyncRequest(BaseModel):
    limit: int = Field(default=5, ge=1, le=25)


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
    return {"username": expected_user, "can_review": can_review(expected_user)}


@app.post("/api/v1/auth/logout")
def logout(response: Response):
    response.delete_cookie("qa_session", path="/")
    return {"status": "signed_out"}


@app.get("/api/v1/auth/me")
def current_user(username: str = Depends(require_dashboard_access)):
    anonymous_review = (
        username == "anonymous" and not DASHBOARD_AUTH_ENABLED
        and INTERNAL_ANONYMOUS_REVIEW_ENABLED
    )
    return {
        "username": username,
        "can_review": can_review(username) or anonymous_review,
        "review_mode": "internal_anonymous" if anonymous_review else "authenticated",
        "reviewer_name_required": anonymous_review,
    }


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


@app.get("/api/v1/whisper/health", dependencies=[Depends(require_api_key)])
def whisper_health():
    try:
        return RemoteWhisperTranscriptionProvider().health()
    except (WhisperServiceUnavailable, WhisperServiceError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/metrics", dependencies=[Depends(require_dashboard_access)])
def metrics():
    ingestion = fetch_rows(
        "SELECT status, COUNT(*) AS count FROM IngestedRecordings GROUP BY status"
    )
    evaluation = fetch_rows(
        """SELECT COUNT(*) AS total,
           AVG(e.qa_score) AS average_score,
           SUM(CASE WHEN e.review_status='needs_review' THEN 1 ELSE 0 END) AS needs_review,
           AVG(CASE WHEN e.pass_rate_credit IS NULL THEN NULL
                    ELSE e.pass_rate_credit * 100.0 END) AS pass_rate,
           SUM(CASE WHEN e.conversion_status='converted' THEN 1 ELSE 0 END) AS converted
           FROM CallEvaluations e"""
    )
    return {"ingestion": ingestion, "evaluations": evaluation[0] if evaluation else {}}


def _metadata_value(metadata: dict, *keys: str) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _canonicalize_result(row: dict) -> dict:
    """Expose the result saved by the backend without recalculating it."""
    row["final_result"] = row.get("final_result") or row.get("overall_status")
    return row


def _dashboard_rows():
    rows = fetch_rows(
        """SELECT e.evaluation_id, e.call_group_id, e.agent_name, e.lead_phone,
           e.call_date, e.duration_seconds,
           e.qa_score, e.overall_status, e.review_status, e.calibration_program,
           e.automated_score, e.automated_result, e.final_result,
           e.review_required, e.reviewed, e.reviewed_by, e.reviewed_at,
           e.review_reason, e.decision_source,
           e.source_dialer, e.campaign_id AS routed_campaign_id,
           e.selected_calibration, e.calibration_selection_method,
           e.call_timestamp, e.grading_status, e.grading_json,
           e.processing_error, e.calibration_routing_error, e.review_reason,
           e.transcript_status, r.metadata_json, r.lead_id, r.source,
           (SELECT COUNT(*) FROM IngestedRecordings r3
            WHERE r3.call_group_id=e.call_group_id) AS recording_count
           ,r.raw_disposition, r.canonical_disposition,
           r.disposition_description, r.disposition_resolution_status,
           r.disposition_source_table, r.disposition_source_call_id
           FROM CallEvaluations e
           LEFT JOIN IngestedRecordings r ON r.call_group_id=e.call_group_id
           WHERE r.ingestion_id IS NULL OR r.ingestion_id=(
             SELECT MIN(r2.ingestion_id) FROM IngestedRecordings r2
             WHERE r2.call_group_id=e.call_group_id
           )
           ORDER BY e.call_timestamp DESC"""
    )
    normalized = []
    for row in rows:
        try:
            metadata = json.loads(row.pop("metadata_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        row.update({
            "client": _metadata_value(metadata, "client", "client_name") or "Unmapped Client",
            "client_names": metadata.get("client_names") if isinstance(metadata.get("client_names"), list) else [],
            "dialer": row.get("source_dialer") or _metadata_value(metadata, "source_dialer", "dialer", "vicidial_system", "source") or "unknown dialer",
            "campaign": row.get("routed_campaign_id") or _metadata_value(metadata, "campaign_id", "campaign") or "Unknown campaign",
            "campaign_name": _metadata_value(metadata, "campaign_name", "friendly_campaign_name"),
            "team": _metadata_value(metadata, "team", "user_group") or "Unassigned",
            "agent": row.get("agent_name") or _metadata_value(metadata, "agent_display_name", "agent_username") or "Unknown agent",
            "lead_id": row.get("lead_id") or _metadata_value(metadata, "lead_id"),
            "source": row.get("source") or _metadata_value(metadata, "source_dialer", "vicidial_system", "source"),
            "calibration": row.get("calibration_program") or "Unmapped",
            "raw_disposition": row.get("raw_disposition") or _metadata_value(metadata, "raw_disposition", "transfer_status", "disposition"),
            "canonical_disposition": row.get("canonical_disposition") or _metadata_value(metadata, "canonical_disposition"),
            "disposition_description": row.get("disposition_description") or _metadata_value(metadata, "disposition_description"),
            "disposition_resolution_status": row.get("disposition_resolution_status") or _metadata_value(metadata, "disposition_resolution_status") or "LEGACY_UNKNOWN",
            "disposition_source_table": row.get("disposition_source_table") or _metadata_value(metadata, "disposition_source_table", "source_table"),
            "disposition_source_call_id": row.get("disposition_source_call_id") or _metadata_value(metadata, "disposition_source_call_id", "source_call_id"),
        })
        _canonicalize_result(row)
        normalized.append(row)
    return normalized


DIALER_CALIBRATIONS = (
    ("vicidial_red", "VA"),
    ("vicidial_green", "MAGNOLIA"),
    ("vicidial_blue", "DEBT"),
)


def _dialer_calibration_summary(rows):
    summaries = []
    for dialer, program in DIALER_CALIBRATIONS:
        matching = [
            row for row in rows
            if row.get("dialer", "").casefold() == dialer.casefold()
            or row.get("calibration", "").casefold() == program.casefold()
        ]
        summaries.append({
            "dialer": dialer,
            "program": program,
            "evaluated": len(matching),
            "passed": sum(row.get("overall_status") == "PASS" for row in matching),
            "partial": sum(row.get("overall_status") == "PARTIAL_PASS" for row in matching),
            "failed": sum(row.get("overall_status") == "FAIL" for row in matching),
            "needs_review": sum(
                row.get("overall_status") == "REVIEW_REQUIRED"
                for row in matching
            ),
        })
    return summaries


def _scorecard_summary(rows):
    """Aggregate criterion results without returning customer evidence or transcripts."""
    questions = {}
    for row in rows:
        try:
            grading = json.loads(row.get("grading_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        for criterion in grading.get("criteria", []):
            if not isinstance(criterion, dict):
                continue
            status = str(criterion.get("status") or "").strip().casefold()
            if status not in {"pass", "partial", "fail", "review_required"}:
                continue
            criterion_id = str(criterion.get("criterion_id") or criterion.get("key") or "").strip()
            if not criterion_id:
                continue
            label = str(
                criterion.get("description") or criterion.get("name") or criterion_id
            ).strip()
            item = questions.setdefault(criterion_id, {
                "criterion_id": criterion_id, "question": label,
                "count": 0, "passed": 0, "partial": 0, "failed": 0,
                "review": 0,
            })
            item["count"] += 1
            if status == "pass":
                item["passed"] += 1
            elif status == "partial":
                item["partial"] += 1
            elif status == "fail":
                item["failed"] += 1
            else:
                item["review"] += 1
    result = []
    for item in questions.values():
        item["percent"] = round(
            ((item["passed"] + item["partial"] * 0.5) / item["count"]) * 100, 1
        ) if item["count"] else 0
        result.append(item)
    return sorted(result, key=lambda item: (item["percent"], item["question"]))


def _trend_summary(rows):
    days = {}
    for row in rows:
        day = (row.get("call_date") or row.get("call_timestamp") or "unknown")[:10]
        item = days.setdefault(day, {"label": day, "count": 0, "scores": [], "pass": 0, "review": 0})
        item["count"] += 1
        if row.get("qa_score") is not None:
            item["scores"].append(float(row["qa_score"]))
        item["pass"] += row.get("overall_status") == "PASS"
        item["review"] += row.get("overall_status") == "REVIEW_REQUIRED"
    return [{
        "label": item["label"], "count": item["count"],
        "average_score": round(sum(item["scores"]) / len(item["scores"]), 1) if item["scores"] else None,
        "pass_rate": round(item["pass"] / item["count"] * 100, 1) if item["count"] else 0,
        "review_rate": round(item["review"] / item["count"] * 100, 1) if item["count"] else 0,
    } for _, item in sorted(days.items())]


@app.get("/api/v1/dashboard/filter-options", dependencies=[Depends(require_dashboard_access)])
def dashboard_filter_options(
    dialer: str | None = Query(default=None, max_length=100),
    campaign: str | None = Query(default=None, max_length=100),
):
    rows = _dashboard_rows()

    if dialer and dialer != "all":
        rows = [
            row for row in rows
            if row["dialer"].casefold() == dialer.casefold()
        ]

    if campaign and campaign != "all":
        rows = [
            row for row in rows
            if row["campaign"].casefold() == campaign.casefold()
        ]

    unique = lambda key: sorted({
        row[key] for row in rows
        if row.get(key)
    })
    clients = sorted({name for row in rows for name in (row.get("client_names") or [row.get("client")]) if name})
    grouped = {}
    for row in rows:
        grouped.setdefault(row["team"], set()).add(row["agent"])

    # Canonical dialer names used by the dashboard.
    dialers = [dialer for dialer, _ in DIALER_CALIBRATIONS]

    return {
        "dialers": dialers,
        "campaigns": unique("campaign"),
        "clients": clients,
        "teams": unique("team"),
        "agents": unique("agent"),
        "agents_by_team": {
            team: sorted(agents)
            for team, agents in sorted(grouped.items())
        },
        "results": [
            "PASS",
            "PARTIAL_PASS",
            "FAIL",
            "HANGUP",
            "REVIEW_REQUIRED",
        ],
        "raw_dispositions": unique("raw_disposition"),
        "canonical_dispositions": unique("canonical_disposition"),
        "disposition_resolution_statuses": unique("disposition_resolution_status"),
    }

# user select the dialer, rbg, then it connects to the linux server
def get_dialer_server(dialer: str) -> dict:
    server = DIALER_SERVERS.get(dialer)


    if server is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown dialer: {dialer}",
        )

    return server


#get the actual dialer connection path
@app.get(
    "/api/v1/dialers/{dialer}/connection",
    dependencies=[Depends(require_api_key)],
)


def dialer_connection(dialer: str):
    # Validate that the requested dropdown value is a configured dialer.
    get_dialer_server(dialer)

    try:
        with SFTPRecordingConnector(dialer) as connector:
            return {
                "dialer": dialer,
                "connected": True,
                "server": connector.server["name"] or dialer,
            }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not connect to {dialer}: {exc}",
        )


@app.get(
    "/api/v1/dialers/{dialer}/recordings",
    dependencies=[Depends(require_api_key)],
)

# this accepts the dialer name and immediately uses it for the connector
def dialer_recordings(dialer: str):
    if dialer not in DIALER_SERVERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown dialer: {dialer}",
        )

    try:
        with SFTPRecordingConnector(dialer) as connector:
            recordings = connector.discover()

            return {
                "dialer": dialer,
                "connected": True,
                "count": len(recordings),
                "recordings": [
                    {
                        "filename": recording.filename,
                        "path": recording.path,
                        "size": recording.size,
                        "modified_at": recording.modified_at,
                    }
                    for recording in recordings
                ],
            }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Unable to connect to {dialer}: {exc}",
        )

@app.get("/api/v1/dashboard", dependencies=[Depends(require_dashboard_access)])
def dashboard(
    dialer: str | None = Query(default=None, max_length=100),
    campaign: str | None = Query(default=None, max_length=100),
    client: str | None = Query(default=None, max_length=100),
    team: str | None = Query(default=None, max_length=100),
    agent: str | None = Query(default=None, max_length=100),
    result: str | None = Query(default=None, max_length=40),
    raw_disposition: str | None = Query(default=None, max_length=40),
    canonical_disposition: str | None = Query(default=None, max_length=80),
    disposition_resolution_status: str | None = Query(default=None, max_length=40),
    date_from: str | None = Query(default=None, max_length=20),
    date_to: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=200),
    search: str | None = Query(default=None, max_length=40),
    search_type: str = Query(default="auto", max_length=20),
):
    rows = _dashboard_rows()
    if search:
        authoritative_matches = _search_authoritative_vicidial(search, search_type, dialer)
        matched_identities = {
            (str(source).casefold(), str(lead_id))
            for source, lead_id in authoritative_matches
        }
        rows = [
            row for row in rows
            if str(row.get("raw_disposition") or "").upper() == "XFER"
            and (
                str(row.get("source") or row.get("dialer") or "").casefold(),
                str(row.get("lead_id") or ""),
            ) in matched_identities
        ]
    def matches(row, value, key):
        if key == "client" and value and value != "all":
            return value.casefold() in {str(name).casefold() for name in (row.get("client_names") or [row.get("client")])}
        return not value or value == "all" or str(row.get(key) or "").casefold() == value.casefold()
    rows = [row for row in rows if all((
        matches(row, dialer, "dialer"), matches(row, campaign, "campaign"),
        matches(row, client, "client"), matches(row, team, "team"),
        matches(row, agent, "agent"), matches(row, result, "overall_status"),
        matches(row, raw_disposition, "raw_disposition"),
        matches(row, canonical_disposition, "canonical_disposition"),
        matches(row, disposition_resolution_status, "disposition_resolution_status"),
        (not date_from or (row.get("call_date") or "") >= date_from),
        (not date_to or (row.get("call_date") or "") <= date_to),
        (not q or q.casefold() in " ".join(str(row.get(k) or "") for k in ("agent", "client", "campaign", "dialer")).casefold()),
    ))]
    qa_rows = [row for row in rows if str(row.get("raw_disposition") or "").upper() == "XFER"]
    total = len(qa_rows)
    passing = sum(row.get("overall_status") == "PASS" for row in qa_rows)
    fail = sum(row.get("overall_status") == "FAIL" for row in qa_rows)
    review = sum(row.get("overall_status") == "REVIEW_REQUIRED" for row in qa_rows)
    hangup = sum(row.get("overall_status") == "HANGUP" or row.get("qa_outcome") == "HANGUP" for row in qa_rows)
    scores = [row["qa_score"] for row in qa_rows if row.get("qa_score") is not None]
    durations = [float(row["duration_seconds"]) for row in qa_rows if row.get("duration_seconds") is not None]
    disposition_counts = {}
    for row in rows:
        disposition = str(row.get("canonical_disposition") or "DISPOSITION_UNRESOLVED")
        disposition_counts[disposition] = disposition_counts.get(disposition, 0) + 1
    def counts(key):
        result = {}
        for row in rows:
            result[row[key]] = result.get(row[key], 0) + 1
        return [{"label": label, "count": count} for label, count in sorted(result.items(), key=lambda item: (-item[1], item[0]))]
    trend = {}
    for row in rows:
        day = (row.get("call_date") or row.get("call_timestamp") or "unknown")[:10]
        trend[day] = trend.get(day, 0) + 1
    return {
        "sample_data": False, "summary": {
            "total": total, "pass_rate": round(passing / total * 100, 1) if total else 0,
            "fail_rate": round(fail / total * 100, 1) if total else 0,
            "review_rate": round(review / total * 100, 1) if total else 0,
            "hangup_count": hangup, "hangup_rate": round(hangup / total * 100, 1) if total else 0,
            "average_score": round(sum(scores) / len(scores), 1) if scores else None,
            "average_audio_duration": round(sum(durations) / len(durations), 1) if durations else None,
            "recordings_found": sum(int(row.get("recording_count") or 0) for row in rows),
            "successfully_transferred_graded": total,
            "transfer_no_pickup": disposition_counts.get("TRANSFER_NO_PICKUP", 0),
            "hangup_on_transfer": disposition_counts.get("HANGUP_ON_TRANSFER", 0),
            "disposition_unresolved": disposition_counts.get("DISPOSITION_UNRESOLVED", 0),
            "excluded_non_xfer": sum(
                count for code, count in disposition_counts.items()
                if code not in {"TRANSFERRED", "DISPOSITION_UNRESOLVED"}
            ),
        },
        "by_disposition": [{"label": label, "count": count} for label, count in sorted(disposition_counts.items())],
        "over_time": [{"label": label, "count": count} for label, count in sorted(trend.items())],
        "trends": _trend_summary(qa_rows),
        "scorecard": _scorecard_summary(qa_rows),
        "by_client": counts("client"), "by_campaign": counts("campaign"),
        "by_dialer": counts("dialer"), "by_agent": counts("agent"), "by_team": counts("team"),
        "by_calibration": counts("calibration"),
        "calibrations": _dialer_calibration_summary(rows),
    }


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


@app.post("/api/v1/ingestions/{ingestion_id}/retry", dependencies=[Depends(require_api_key)])
def retry_ingestion(ingestion_id: int, request: RetryRequest):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT status, local_path FROM IngestedRecordings WHERE ingestion_id=?",
            (ingestion_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Ingestion not found")
        if row["status"] not in {"failed", "download_failed", "process_failed"}:
            raise HTTPException(status_code=409, detail="Only failed recordings can be retried")
        status = "queued" if row["local_path"] else "discovered"
        conn.execute(
            """UPDATE IngestedRecordings SET status=?, last_error=NULL,
               next_attempt_at=NULL, attempts=0, processing_attempts=0,
               updated_at=? WHERE ingestion_id=?""",
            (status, datetime.now(timezone.utc).isoformat(), ingestion_id),
        )
        conn.commit()
        return {"status": status, "ingestion_id": ingestion_id, "reason": request.reason}
    finally:
        conn.close()

# depreciated code, legacy
@app.post("/api/v1/recordings/upload", dependencies=[Depends(require_api_key)])
async def upload_recording(
    request: Request,
    filename: str = Query(min_length=1, max_length=255),
    agent_name: str | None = Query(default=None, max_length=200),
    call_date: str | None = Query(default=None, max_length=40),
    duration: int | None = Query(default=None, ge=1, le=86400),
    hangup: str | None = Query(default=None, max_length=40),
    transfer_ext: str | None = Query(default=None, max_length=100),
    interaction_id: str | None = Query(default=None, max_length=200),
    segment_number: int | None = Query(default=None, ge=1, le=1000),
    total_segments: int | None = Query(default=None, ge=1, le=1000),
):
    """Stream one browser upload into the durable ingestion queue."""
    if not ALLOW_MANUAL_UPLOAD:
        raise HTTPException(
            status_code=404,
            detail="Manual recording upload is disabled; recordings are imported from VICIdial.",
        )
    safe_filename = Path(filename).name
    suffix = Path(safe_filename).suffix.lower()
    if safe_filename != filename or suffix not in ALLOWED_AUDIO_SUFFIXES:
        raise HTTPException(status_code=400, detail="Only MP3 and WAV files are supported")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds the {MAX_UPLOAD_MB} MB upload limit",
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header") from exc

    INGEST_DIR.mkdir(parents=True, exist_ok=True)
    queue_id = uuid.uuid4().hex
    destination = INGEST_DIR / f"{queue_id}{suffix}"
    size = 0
    digest = hashlib.sha256()
    try:
        # A large userspace buffer substantially reduces filesystem write calls
        # for LAN uploads while retaining the one-pass streaming memory bound.
        with destination.open("xb", buffering=4 * 1024 * 1024) as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"File exceeds the {MAX_UPLOAD_MB} MB upload limit")
                digest.update(chunk)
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
            checksum = digest.hexdigest()
            duplicate = conn.execute(
                """SELECT ingestion_id, status FROM IngestedRecordings
                   WHERE checksum_sha256=? ORDER BY ingestion_id LIMIT 1""",
                (checksum,),
            ).fetchone()
            if duplicate:
                destination.unlink(missing_ok=True)
                return {
                    "status": "duplicate", "ingestion_id": duplicate["ingestion_id"],
                    "filename": safe_filename, "size": size,
                    "detail": "This recording is already in the queue.",
                }
            enqueue_local_recording(
                conn, queue_id=queue_id, filename=safe_filename,
                local_path=destination, size=size, metadata=metadata,
                checksum=checksum,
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
    return {
        "status": "queued", "ingestion_id": ingestion_id,
        "filename": safe_filename, "size": size,
    }


_RECORDING_SEARCH_PATTERN = re.compile(r"^[0-9+().\-\s]+$")
_SEARCH_TYPES = {"auto", "lead_id", "phone"}


def _normalize_recording_search(value: str, search_type: str) -> tuple[str, str]:
    value = str(value or "").strip()
    mode = str(search_type or "auto").strip().casefold()
    if mode not in _SEARCH_TYPES:
        raise HTTPException(status_code=422, detail="search_type must be auto, lead_id, or phone")
    if not value or len(value) > 40 or not _RECORDING_SEARCH_PATTERN.fullmatch(value):
        raise HTTPException(status_code=422, detail="Search must contain only a Lead ID or phone number")
    digits = "".join(character for character in value if character.isdigit())
    if mode == "lead_id":
        if value != digits or not 1 <= len(digits) <= 20:
            raise HTTPException(status_code=422, detail="Lead ID must be 1 to 20 digits")
        return digits, mode
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if mode == "phone" and len(digits) == 4 and not ALLOW_LAST_FOUR_PHONE_SEARCH:
        raise HTTPException(status_code=403, detail="Last-four phone search is not permitted")
    if mode == "phone" and len(digits) not in ({4} if ALLOW_LAST_FOUR_PHONE_SEARCH else set()) | set(range(7, 16)):
        raise HTTPException(status_code=422, detail="Phone search requires at least seven digits")
    if mode == "auto" and not 1 <= len(digits) <= 20:
        raise HTTPException(status_code=422, detail="Search value has an invalid length")
    return digits, mode


def _source_routes_for_search(dialer: str | None):
    if not dialer or dialer == "all":
        return list(VICIDIAL_SOURCE_ROUTES.items())
    key = str(dialer).strip().casefold().removeprefix("vicidial_")
    route = VICIDIAL_SOURCE_ROUTES.get(key)
    if not route:
        raise HTTPException(status_code=422, detail="Unknown dialer source")
    return [(key, route)]


def _search_authoritative_vicidial(
    value: str, search_type: str, dialer: str | None
) -> dict[tuple[str, str], str]:
    """Return source-scoped Lead IDs with masked authoritative phone values."""
    digits, mode = _normalize_recording_search(value, search_type)
    routes = _source_routes_for_search(dialer)

    def query_leads(by_phone: bool) -> dict[tuple[str, str], str]:
        matches: dict[tuple[str, str], str] = {}
        successful_sources = 0
        for color, route in routes:
            connection = None
            try:
                connection = VicidialRecordingConnector(color, route, max_downloads=1).connect_source()
                with connection.cursor() as cursor:
                    if by_phone and len(digits) == 4:
                        cursor.execute(
                            "SELECT lead_id, phone_number FROM vicidial_list "
                            "WHERE RIGHT(phone_number, 4)=%s ORDER BY lead_id DESC LIMIT 200",
                            (digits,),
                        )
                    elif by_phone:
                        variants = tuple(dict.fromkeys((digits, "1" + digits)))
                        cursor.execute(
                            "SELECT lead_id, phone_number FROM vicidial_list "
                            "WHERE phone_number IN (%s,%s) ORDER BY lead_id DESC LIMIT 200",
                            variants,
                        )
                    else:
                        cursor.execute(
                            "SELECT lead_id, phone_number FROM vicidial_list "
                            "WHERE lead_id=%s LIMIT 2",
                            (digits,),
                        )
                    rows = cursor.fetchall()
                successful_sources += 1
                source = f"vicidial_{color}"
                for row in rows:
                    matches[(source, str(row["lead_id"]))] = mask_phone(row.get("phone_number"))
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "VICIdial recording search source unavailable: source=%s error=%s",
                    color, type(exc).__name__,
                )
            finally:
                if connection is not None:
                    connection.close()
        if not successful_sources:
            raise HTTPException(status_code=503, detail="Recording search sources are unavailable")
        return matches

    if mode in {"auto", "lead_id"} and value.strip().isdigit():
        lead_matches = query_leads(False)
        if lead_matches or mode == "lead_id":
            return lead_matches
    if len(digits) == 4 and not ALLOW_LAST_FOUR_PHONE_SEARCH:
        raise HTTPException(status_code=403, detail="Last-four phone search is not permitted")
    if len(digits) < 7 and len(digits) != 4:
        raise HTTPException(status_code=422, detail="Phone search requires at least seven digits")
    return query_leads(True)


@app.get("/api/v1/calls", dependencies=[Depends(require_dashboard_access)])
def calls(
    q: str | None = Query(default=None, max_length=200),
    search: str | None = Query(default=None, max_length=40),
    search_type: str = Query(default="auto", max_length=20),
    program: str | None = Query(default=None, max_length=50),
    dialer: str | None = Query(default=None, max_length=100),
    campaign: str | None = Query(default=None, max_length=100),
    client: str | None = Query(default=None, max_length=100),
    team: str | None = Query(default=None, max_length=100),
    agent: str | None = Query(default=None, max_length=100),
    payout_code: str | None = Query(default=None, max_length=100),
    grade: str | None = Query(default=None, max_length=30),
    review_status: str | None = Query(default=None, max_length=40),
    raw_disposition: str | None = Query(default=None, max_length=40),
    canonical_disposition: str | None = Query(default=None, max_length=80),
    disposition_resolution_status: str | None = Query(default=None, max_length=40),
    call_date: str | None = Query(default=None, max_length=20),
    date_from: str | None = Query(default=None, max_length=20),
    date_to: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    where, params = [], []
    authoritative_matches: dict[tuple[str, str], str] = {}
    if search:
        authoritative_matches = _search_authoritative_vicidial(search, search_type, dialer)
        where.append("UPPER(COALESCE(r.raw_disposition,''))='XFER'")
        if authoritative_matches:
            identity_clauses = []
            for source_name, lead_id in authoritative_matches:
                identity_clauses.append("(r.source=? AND r.lead_id=?)")
                params.extend((source_name, lead_id))
            where.append("(" + " OR ".join(identity_clauses) + ")")
        else:
            where.append("1=0")
    if q:
        needle = f"%{q.casefold()}%"
        where.append("""LOWER(COALESCE(e.call_uuid,'') || ' ' || COALESCE(e.agent_name,'') || ' ' ||
          COALESCE(e.lead_phone,'') || ' ' || COALESCE(e.call_date,'') || ' ' ||
          COALESCE(e.detected_loan_type,'') || ' ' || COALESCE(r.metadata_json,'')) LIKE ?""")
        params.append(needle)
    if program:
        where.append("UPPER(COALESCE(e.calibration_program,e.detected_loan_type,''))=UPPER(?)")
        params.append(program)
    metadata_filters = {
        "dialer": ("dialer", "vicidial_system", "source"),
        "campaign": ("campaign_id", "campaign"), "client": ("client", "client_name"),
        "team": ("team", "user_group"), "agent": ("agent_username", "agent_display_name"),
    }
    for value, keys in ((dialer, metadata_filters["dialer"]), (campaign, metadata_filters["campaign"]),
                        (client, metadata_filters["client"]), (team, metadata_filters["team"]),
                        (agent, metadata_filters["agent"])):
        if value and value != "all":
            where.append("LOWER(COALESCE(r.metadata_json,'')) LIKE ?")
            params.append("%" + value.casefold() + "%")
    if payout_code:
        where.append("LOWER(COALESCE(r.metadata_json,'')) LIKE ?")
        params.append(f'%"payout_code": "{payout_code.casefold()}%')
    if review_status:
        where.append("e.review_status=?")
        params.append(review_status)
    for value, column in (
        (raw_disposition, "r.raw_disposition"),
        (canonical_disposition, "r.canonical_disposition"),
        (disposition_resolution_status, "r.disposition_resolution_status"),
    ):
        if value and value != "all":
            where.append(f"UPPER(COALESCE({column},''))=UPPER(?)")
            params.append(value)
    if call_date:
        where.append("e.call_date=?")
        params.append(call_date)
    if date_from:
        where.append("e.call_date>=?")
        params.append(date_from)
    if date_to:
        where.append("e.call_date<=?")
        params.append(date_to)
    if grade == "pass": where.append("e.overall_status='PASS'")
    elif grade == "fail": where.append("e.overall_status='FAIL'")
    elif grade == "review": where.append("e.overall_status='REVIEW_REQUIRED'")
    clause = " WHERE " + " AND ".join(where) if where else ""
    base = """ FROM CallEvaluations e
             LEFT JOIN IngestedRecordings r ON r.call_group_id=e.call_group_id"""
    rows = fetch_rows(
        """SELECT DISTINCT e.evaluation_id, e.call_uuid, e.call_group_id, e.agent_name,
           e.lead_phone, e.call_date, e.duration_seconds, e.detected_loan_type,
           e.category, e.calibration_program, e.overall_status, e.pass_rate_credit,
           e.qa_score, e.review_status, e.call_timestamp, e.source_dialer,
           e.automated_score, e.automated_result, e.final_result,
           e.review_required, e.reviewed, e.reviewed_by, e.reviewed_at,
           e.review_reason, e.decision_source,
           e.campaign_id AS routed_campaign_id, e.list_id,
           e.selected_calibration, e.calibration_selection_method,
           e.calibration_key, e.calibration_selection_reason,
           e.calibration_routing_error, e.recording_id, e.disposition,
           e.transcript_status, e.transcript_length, e.grading_status,
           e.review_reason, e.processing_error, e.is_gradable,
           e.non_gradable_reason_code, e.non_gradable_reason_detail,
           e.audio_format, e.audio_duration_seconds, e.audio_validation_status,
           e.transcript_word_count, e.grading_json,
           e.agent_correlation_status, e.agent_correlation_method,
           e.agent_correlation_reason, e.agent_correlated_at, r.metadata_json,
           r.raw_disposition, r.canonical_disposition, r.disposition_description,
           r.disposition_resolution_status, r.disposition_source_table,
           r.disposition_source_call_id""" + base + clause +
           " ORDER BY e.call_timestamp DESC LIMIT ? OFFSET ?",
        tuple(params + [limit, offset]),
    )
    for row in rows:
        row["lead_phone"] = mask_phone(row.get("lead_phone"))
        try:
            metadata = json.loads(row.pop("metadata_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        for key in ("lead_id", "vicidial_system", "campaign_id", "user_group",
                    "transfer_status", "uniqueid", "source_table", "client",
                    "client_names", "partners", "primary_client_name",
                    "boberdoo_response_status", "program_code", "payout_code"):
            row[key] = row.get(key) or metadata.get(key)
        for key in (
            "raw_disposition", "canonical_disposition", "disposition_description",
            "disposition_resolution_status", "disposition_source_table",
            "disposition_source_call_id",
        ):
            row[key] = metadata.get(key)
        row["source_dialer"] = row.get("source_dialer") or metadata.get("source_dialer") or metadata.get("vicidial_system")
        identity = (str(row.get("source_dialer") or ""), str(row.get("lead_id") or ""))
        if search:
            row["lead_phone"] = authoritative_matches.get(identity, "***")
        row["campaign_id"] = row.get("routed_campaign_id") or metadata.get("campaign_id")
        row.pop("routed_campaign_id", None)
        row["client"] = _metadata_value(metadata, "client", "client_name") or "Unknown Client"
        _canonicalize_result(row)
        row.pop("grading_json", None)
    total = fetch_rows("SELECT COUNT(DISTINCT e.evaluation_id) AS total" + base + clause, tuple(params))[0]["total"]
    return {"items": rows, "limit": limit, "offset": offset, "total": total}


def _export_rows():
    rows = fetch_rows("""SELECT e.evaluation_id, e.call_uuid AS lead_id, e.agent_name,
        e.lead_phone, e.call_date, COALESCE(e.calibration_program,e.detected_loan_type) AS program,
        e.qa_score, e.overall_status, e.review_status, e.reviewed_by, e.reviewed_at,
        e.grading_status, e.grading_json, e.processing_error,
        e.calibration_routing_error, e.review_reason, e.transcript_status, e.qa_summary
        FROM CallEvaluations e ORDER BY e.call_timestamp DESC""")
    for row in rows:
        _canonicalize_result(row)
        row.pop("grading_json", None)
    return rows


@app.get("/api/v1/exports/calls.csv", dependencies=[Depends(require_dashboard_access)])
def export_calls_csv():
    rows = _export_rows(); output = io.StringIO()
    fields = list(rows[0]) if rows else ["evaluation_id", "lead_id", "agent_name", "call_date", "program", "qa_score"]
    writer = csv.DictWriter(output, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=qa-evaluations.csv"})


@app.get("/api/v1/exports/calls.xlsx", dependencies=[Depends(require_dashboard_access)])
def export_calls_excel():
    try:
        import pandas as pd
        output = io.BytesIO()
        pd.DataFrame(_export_rows()).to_excel(output, index=False)
        output.seek(0)
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Excel export dependency is unavailable") from exc
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=qa-evaluations.xlsx"})


@app.get("/api/v1/evaluations/{evaluation_id}", dependencies=[Depends(require_dashboard_access)])
def evaluation(evaluation_id: int):
    rows = fetch_rows(
        """SELECT e.evaluation_id, e.call_uuid, e.call_group_id, e.agent_name,
           e.call_date, e.duration_seconds, e.detected_loan_type, e.category,
           e.qa_score,
           e.qa_feedback, e.qa_summary, e.grading_json, e.review_status,
           e.reviewed_by, e.reviewed_at, e.rubric_version, e.model_name,
           e.calibration_program, e.overall_status, e.pass_rate_credit,
           e.automated_score, e.automated_result, e.final_result,
           e.review_required, e.reviewed, e.decision_source,
           e.source_dialer, e.campaign_id, e.list_id, e.selected_calibration,
           e.calibration_selection_method, e.calibration_key,
           e.calibration_selection_reason, e.calibration_routing_error,
           e.recording_id, e.disposition, e.transcript_status,
           e.transcript_length, e.grading_status, e.review_reason,
           e.processing_error, e.is_gradable, e.non_gradable_reason_code,
           e.non_gradable_reason_detail, e.audio_format, e.audio_duration_seconds,
           e.audio_validation_status, e.transcript_word_count,
           e.agent_correlation_status, e.agent_correlation_method,
           e.agent_correlation_reason, e.agent_correlated_at,
           e.grading_version, e.regraded_at, e.regrade_status, e.regrade_error,
           r.raw_disposition, r.canonical_disposition, r.disposition_description,
           r.disposition_resolution_status, r.disposition_source_table,
           r.disposition_source_call_id
           FROM CallEvaluations e
           LEFT JOIN IngestedRecordings r ON r.ingestion_id=(
             SELECT MIN(r2.ingestion_id) FROM IngestedRecordings r2
             WHERE r2.call_group_id=e.call_group_id)
           WHERE e.evaluation_id=?""",
        (evaluation_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    result = rows[0]
    _canonicalize_result(result)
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
                      r.transcription_status, LENGTH(COALESCE(r.transcription_text,'')) AS transcript_length,
                      m.segment_order
               FROM CallGroupRecordings m JOIN IngestedRecordings r
                 ON r.ingestion_id=m.ingestion_id
               WHERE m.call_group_id=? ORDER BY m.segment_order, r.ingestion_id""",
            (result["call_group_id"],),
        )
        for recording in result["recordings"]:
            recording["playback_token"] = create_audio_token(
                recording["ingestion_id"], QA_SESSION_SECRET,
                AUDIO_TOKEN_TTL_SECONDS,
            )
        metadata_rows = fetch_rows(
            """SELECT metadata_json FROM IngestedRecordings
               WHERE call_group_id=? ORDER BY ingestion_id LIMIT 1""",
            (result["call_group_id"],),
        )
        try:
            result["metadata"] = json.loads(metadata_rows[0]["metadata_json"] or "{}") if metadata_rows else {}
        except (TypeError, json.JSONDecodeError):
            result["metadata"] = {}
        metadata = result["metadata"]
        result["client"] = _metadata_value(metadata, "client", "client_name") or "Unmapped Client"
        result["client_names"] = metadata.get("client_names") if isinstance(metadata.get("client_names"), list) else []
        result["partners"] = metadata.get("partners") if isinstance(metadata.get("partners"), list) else []
        result["source_dialer"] = result.get("source_dialer") or _metadata_value(metadata, "source_dialer", "vicidial_system", "source")
        result["vicidial_system"] = result["source_dialer"]
        result["campaign_id"] = result.get("campaign_id") or _metadata_value(metadata, "campaign_id", "campaign")
        result["list_id"] = result.get("list_id") or _metadata_value(metadata, "list_id")
        result["user_group"] = _metadata_value(metadata, "team", "user_group")
        result["lead_id"] = _metadata_value(metadata, "lead_id")
        result["transfer_status"] = _metadata_value(metadata, "transfer_status", "disposition")
        result["disposition"] = result.get("disposition") or result["transfer_status"]
        result["lead_phone"] = mask_phone(result.get("lead_phone") or _metadata_value(metadata, "lead_phone", "phone"))
    else:
        result["recordings"] = []
        result["metadata"] = {}
    return result


@app.get("/api/v1/evaluations/{evaluation_id}/segments", dependencies=[Depends(require_api_key)])
def evaluation_segments(evaluation_id: int):
    rows = fetch_rows("""SELECT r.ingestion_id, r.filename, r.transcription_segments_json,
        r.segment_number, m.segment_order FROM CallEvaluations e
        JOIN CallGroupRecordings m ON m.call_group_id=e.call_group_id
        JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id
        WHERE e.evaluation_id=? ORDER BY COALESCE(r.segment_number,m.segment_order),r.ingestion_id""", (evaluation_id,))
    items, offset = [], 0.0
    for row in rows:
        try: segments = json.loads(row.get("transcription_segments_json") or "[]")
        except (TypeError, json.JSONDecodeError): segments = []
        canonical = canonicalize_segments(segments)
        maximum = 0.0
        for segment in canonical:
            start = float(segment["start_seconds"]); end = float(segment["end_seconds"])
            items.append({**segment, "ingestion_id": row["ingestion_id"], "filename": row["filename"],
                "start_seconds": offset + start, "end_seconds": offset + end})
            maximum = max(maximum, end)
        offset += maximum
    logging.getLogger(__name__).info("api_transcript_segments evaluation_id=%s returned=%d", evaluation_id, len(items))
    return {"items": items, "duration": offset}


def _system_status_data(*, include_failure_details: bool = False):
    counts = fetch_rows("SELECT status, COUNT(*) AS count FROM IngestedRecordings GROUP BY status")
    failures = fetch_rows("""SELECT ingestion_id, filename, status, attempts, last_error, updated_at
        FROM IngestedRecordings WHERE status IN ('failed','download_failed','process_failed')
        ORDER BY updated_at DESC LIMIT 100""")
    stale_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    stale = fetch_rows(
        """SELECT COUNT(*) AS count FROM IngestedRecordings
           WHERE status IN ('transcribing','grading','processing')
             AND updated_at < ?""",
        (stale_cutoff,),
    )[0]["count"]
    return {"database": "ok", "queue": counts,
        "failures": failures if include_failure_details else [],
        "failed": sum(int(x["count"]) for x in counts if "failed" in x["status"]),
        "active": sum(int(x["count"]) for x in counts if x["status"] in {"discovered","downloading","queued","processing","transcribing","grading"}),
        "stale": int(stale)}


@app.get("/api/v1/system/status")
def system_status(viewer: str = Depends(require_dashboard_access)):
    return _system_status_data(include_failure_details=viewer != "anonymous")


@app.get("/api/v1/admin/regrade", dependencies=[Depends(require_api_key)])
def regrade_status(job_id: int | None = None):
    return job_status(job_id)


@app.post("/api/v1/admin/regrade", dependencies=[Depends(require_api_key)])
def start_regrade(request: RegradeStartRequest):
    return create_regrade_job(request.batch_size, request.sample, request.program)


@app.post("/api/v1/admin/regrade/{job_id}/action", dependencies=[Depends(require_api_key)])
def regrade_action(job_id: int, request: RegradeActionRequest):
    try:
        return set_job_status(job_id, request.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _recent_xfer_rows(limit: int = 25) -> list[dict]:
    rows = fetch_rows(
        """SELECT r.ingestion_id,r.source,r.record_id,r.lead_id,r.call_started_at,
                  r.agent_username,r.metadata_json,e.evaluation_id,e.agent_name
           FROM IngestedRecordings r
           LEFT JOIN CallEvaluations e ON e.call_group_id=r.call_group_id
           WHERE UPPER(COALESCE(r.raw_disposition,''))='XFER'
           ORDER BY r.call_started_at DESC,r.ingestion_id DESC LIMIT ?""",
        (max(1, min(int(limit), 100)),),
    )
    recent = []
    seen = set()
    for row in rows:
        identity = (row.get("source"), row.get("record_id"))
        if identity in seen:
            continue
        seen.add(identity)
        try:
            metadata = json.loads(row.get("metadata_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        correlation_status = metadata.get("agent_correlation_status") or "PENDING"
        recent.append({
            "ingestion_id": row.get("ingestion_id"),
            "evaluation_id": row.get("evaluation_id"),
            "source": row.get("source"),
            "recording_id": row.get("record_id"),
            "lead_id": row.get("lead_id"),
            "call_started_at": row.get("call_started_at"),
            "agent": row.get("agent_name") or metadata.get("metadata_agent_name")
                     or row.get("agent_username"),
            "agent_correlation_status": correlation_status,
            "campaign": metadata.get("campaign_id") or metadata.get("campaign"),
            "client": metadata.get("client_name") or metadata.get("client"),
            "team": metadata.get("user_group") or metadata.get("team"),
            "disposition": "XFER",
        })
    return recent


@app.get("/api/v1/connectors/health")
def connector_health(viewer: str = Depends(require_dashboard_access)):
    status = _system_status_data(include_failure_details=False)
    saved_health = read_health()
    connectors = {}
    for source, route in VICIDIAL_SOURCE_ROUTES.items():
        if route.get("enabled", True):
            source_key = source if source.startswith("vicidial_") else f"vicidial_{source}"
            connectors[source_key] = saved_health.get(source_key) or saved_health.get(source) or {
                "database_status": "unknown",
                "recording_server_status": "unknown",
                "error": "No completed synchronization cycle has been recorded",
            }
    return {
        "connectors": connectors,
        "pending_jobs": status["active"],
        "failed_jobs": status["failed"],
        "recent_xfers": _recent_xfer_rows(),
        "manual_sync_allowed": viewer != "anonymous",
    }


@app.post("/api/v1/connectors/sync", dependencies=[Depends(require_api_key)])
def connector_sync(request: ConnectorSyncRequest):
    return sync_all(request.limit)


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
    dependencies=[Depends(require_audio_access)],
)
def recording_audio(ingestion_id: int):
    rows = fetch_rows(
        "SELECT local_path, filename FROM IngestedRecordings WHERE ingestion_id=?",
        (ingestion_id,),
    )
    if not rows or not rows[0].get("local_path"):
        raise HTTPException(status_code=404, detail="Recording not found")
    stored_path = Path(rows[0]["local_path"])
    allowed_root = Path(INGEST_DIR).resolve()
    path = stored_path.resolve()
    if path != allowed_root and allowed_root not in path.parents:
        # Migrated rows may retain the old server prefix. Only remap the safe
        # basename into the configured audio root; parent directories are never trusted.
        path = (allowed_root / stored_path.name).resolve()
    if path.parent != allowed_root and allowed_root not in path.parents:
        raise HTTPException(status_code=403, detail="Recording path is outside the audio store")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Recording file is unavailable")
    return FileResponse(path, filename=rows[0].get("filename") or path.name)


@app.post("/api/v1/evaluations/{evaluation_id}/review")
def review(
    evaluation_id: int,
    review_request: ReviewRequest,
    http_request: Request,
    access: dict = Depends(review_access),
):
    reviewer = access["reviewer"] or str(review_request.reviewer_name or "").strip()
    if not reviewer:
        raise HTTPException(status_code=422, detail="Reviewer name or initials are required")
    audit_context = {
        "auth_mode": access["mode"],
        "identity_verified": access["identity_verified"],
        "identity_source": "authenticated_session" if access["identity_verified"] else "entered_unverified",
        "client_host": http_request.client.host if http_request.client else None,
        "user_agent": http_request.headers.get("user-agent", "")[:500],
    }
    conn = get_connection()
    try:
        result = submit_review(
            conn, evaluation_id, reviewer, review_request.decision,
            review_request.reason, audit_context=audit_context,
        )
        return {**result, "reviewer_identity_verified": access["identity_verified"]}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        conn.close()


# Keep this mount last so the API routes above take precedence. This lets the
# production React build and API run from one origin without a separate proxy.
frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
