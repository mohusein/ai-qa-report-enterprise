"""FastAPI service for calls, evaluations, reviews, and pipeline health."""
from __future__ import annotations
from criterion_credit import question_credit

import json
import hashlib
import csv
import io
import logging
import os
import re
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from config import DIALER_SERVERS
from ingestion.sftp_connector import SFTPRecordingConnector
from ingestion.vicidial_connector import VicidialRecordingConnector
from worker_metrics import worker_metrics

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
    VICIDIAL_SOURCE_ROUTES, QA_REVIEWERS, OPENAI_API_KEY, OPENAI_BASE_URL,
)
from assistant_config import (
    QA_ASSISTANT_ENABLED, QA_ASSISTANT_MODEL_ENABLED, QA_ASSISTANT_MODEL,
    QA_ASSISTANT_MAX_HISTORY, QA_ASSISTANT_MAX_TRANSCRIPT_CHARS,
)
from db import enqueue_local_recording, fetch_rows, get_connection, init_db, submit_review, \
    fetch_worker_metrics_snapshots
from file_parser import parse_filename
from security import (
    create_audio_token, create_session_token, dashboard_credentials, mask_phone,
    verify_audio_token, verify_password, verify_session_token,
)
from transcription import (
    RemoteWhisperTranscriptionProvider, WhisperServiceError,
    WhisperServiceUnavailable,
)
from vicidial_db_sync import read_health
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


def require_dashboard_access(
    x_api_key: str = Header(default=""),
    qa_session: str = Cookie(default=""),
) -> str:
    if API_KEY and x_api_key:
        if secrets.compare_digest(x_api_key, API_KEY):
            return "service"
    username: str | None = verify_session_token(qa_session, QA_SESSION_SECRET)
    if username:
        return username
    if not DASHBOARD_AUTH_ENABLED:
        return "anonymous"
    raise HTTPException(status_code=401, detail="Authentication required")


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
    max_recordings: int | None = Field(default=None, ge=1, strict=True)


class RegradeActionRequest(BaseModel):
    action: str


class AssistantContext(BaseModel):
    dialer: str = Field(default="all", max_length=100)
    campaign: str = Field(default="all", max_length=100)
    client: str = Field(default="all", max_length=100)
    agent: str = Field(default="all", max_length=100)
    team: str = Field(default="all", max_length=100)
    result: str = Field(default="all", max_length=40)
    raw_disposition: str = Field(default="all", max_length=40)
    canonical_disposition: str = Field(default="all", max_length=80)
    disposition_resolution_status: str = Field(default="all", max_length=40)
    date_from: str = Field(default="", max_length=20)
    date_to: str = Field(default="", max_length=20)
    q: str = Field(default="", max_length=200)
    page: str = Field(default="overview", max_length=40)
    evaluation_id: int | None = Field(default=None, ge=1)


class AssistantMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class AssistantChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    context: AssistantContext = Field(default_factory=AssistantContext)
    conversation_id: str | None = Field(default=None, max_length=100)
    history: list[AssistantMessage] = Field(default_factory=list, max_length=20)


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
    if os.getenv("QA_PRELOAD_DASHBOARD", "false").lower() in {"1", "true", "yes"}:
        _dashboard_rows()


@app.get("/health")
def health():
    try:
        fetch_rows("SELECT 1 AS ready")
        return {"status": "ok", "database": "ok"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.get("/api/v1/whisper/health", dependencies=[Depends(require_dashboard_access)])
def whisper_health():
    try:
        return RemoteWhisperTranscriptionProvider().health()
    except (WhisperServiceUnavailable, WhisperServiceError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get(
    "/api/v1/costs/summary",
    dependencies=[Depends(require_dashboard_access)]
)
def token_cost_summary():
    """Return recorded token usage and cost totals."""

    rows = fetch_rows(
        """
        SELECT
            provider,
            request_cost,
            uncached_input_tokens,
            cached_input_tokens,
            output_tokens
        FROM TokenCostRecords
        """
    )

    total_cost = Decimal("0")
    by_provider: dict[str, Decimal] = {}

    uncached_input_tokens = 0
    cached_input_tokens = 0
    output_tokens = 0

    for row in rows:
        provider = row["provider"]
        cost = Decimal(row["request_cost"])

        total_cost += cost

        by_provider[provider] = (
            by_provider.get(provider, Decimal("0")) + cost
        )

        uncached_input_tokens += row["uncached_input_tokens"]
        cached_input_tokens += row["cached_input_tokens"]
        output_tokens += row["output_tokens"]

    return {
        "total_cost": str(total_cost),
        "request_count": len(rows),
        "uncached_input_tokens": uncached_input_tokens,
        "cached_input_tokens": cached_input_tokens,
        "output_tokens": output_tokens,
        "by_provider": {
            name: str(cost)
            for name, cost in by_provider.items()
        },
    }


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


@app.get(
    "/api/v1/worker/metrics",
    dependencies=[Depends(require_dashboard_access)],
)
def get_worker_metrics() -> dict[str, Any]:
    """Return worker performance metrics from the database."""
    return {
        "workers": fetch_worker_metrics_snapshots()
    }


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


def _recording_dimensions(row: dict, metadata: dict) -> dict:
    """Use the same field precedence for dropdown options and recording rows."""
    return {
        "client": _metadata_value(metadata, "client", "client_name") or "Unmapped Client",
        "client_names": metadata.get("client_names") if isinstance(metadata.get("client_names"), list) else [],
        "dialer": row.get("source_dialer") or _metadata_value(metadata, "source_dialer", "dialer", "vicidial_system", "source") or "unknown dialer",
        "campaign": row.get("routed_campaign_id") or _metadata_value(metadata, "campaign_id", "campaign") or "Unknown campaign",
        "team": _metadata_value(metadata, "team", "user_group") or "Unassigned",
        "agent": row.get("agent_name") or _metadata_value(metadata, "agent_display_name", "agent_username") or "Unknown agent",
        "payout_code": _metadata_value(metadata, "payout_code"),
    }


def _recording_dimension_predicate(**filters) -> str | None:
    active = {key: value.casefold() for key, value in filters.items()
              if isinstance(value, str) and value and value != "all"}
    if not active:
        return None
    def matches(row):
        for key, value in active.items():
            values = (row.get("client_names") or [row.get("client")]) if key == "client" else [row.get(key)]
            if value not in {str(item or "").casefold() for item in values}:
                return False
        return True
    # Reuse the normalized, short-lived dashboard snapshot that supplied the
    # dropdowns. Apply IDs in SQL before pagination and counting. Only database
    # integer IDs enter this literal list, avoiding bind limits on large pools.
    identifiers = {int(row["evaluation_id"]) for row in _dashboard_rows() if matches(row)}
    return "e.evaluation_id IN (" + ",".join(map(str, sorted(identifiers))) + ")" if identifiers else "1=0"


def _dashboard_rows():
    from api.dashboard_performance import fetch_dashboard_records
    rows = fetch_dashboard_records(fetch_rows,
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
            **_recording_dimensions(row, metadata),
            "campaign_name": _metadata_value(metadata, "campaign_name", "friendly_campaign_name"),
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
            credit_status, earned = question_credit(criterion)
            weight = criterion.get("points", criterion.get("points_available"))
            # Legacy unweighted results retain their existing fraction.
            fraction = (earned / weight if earned is not None and weight else
                        {"pass": 1, "partial": .5}.get(status, 0) if weight is None else 0)
            item["credit"] = item.get("credit", 0) + fraction
            status = credit_status if weight is not None else ("pass" if status == "partial" else status)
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
            (item.pop("credit", 0) / item["count"]) * 100, 1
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
        # Historical records can contain this invalid Blue Vici campaign.
        "campaigns": [
            value for value in unique("campaign")
            if " ".join(value.replace("_", " ").split()).casefold() != "16600 va"
        ],
        "clients": clients,
        "teams": unique("team"),
        "agents": unique("agent"),
        "agents_by_team": {
            team: sorted(agents)
            for team, agents in sorted(grouped.items())
        },
        "results": [
            "PASS",
            "FAIL",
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
    dependencies=[Depends(require_dashboard_access)],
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
    dependencies=[Depends(require_dashboard_access)],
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
        (not q or q.casefold() in " ".join(str(row.get(k) or "") for k in ("agent", "client", "campaign", "dialer")).casefold()),
    ))]
    # Coverage follows the other filters, but remains available when dates match no calls.
    available_dates = []
    for row in rows:
        if str(row.get("raw_disposition") or "").upper() != "XFER":
            continue
        try:
            available_dates.append(date.fromisoformat(str(row.get("call_date") or "")).isoformat())
        except ValueError:
            continue
    available_date_range = ({"date_from": min(available_dates), "date_to": max(available_dates)}
                            if available_dates else None)
    rows = [row for row in rows
            if (not date_from or (row.get("call_date") or "") >= date_from)
            and (not date_to or (row.get("call_date") or "") <= date_to)]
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
        "available_date_range": available_date_range,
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


def _assistant_rows(context: AssistantContext) -> list[dict]:
    """Apply allow-listed dashboard filters to the normalized read model."""
    rows = _dashboard_rows()
    def matches(row: dict, value: str, key: str) -> bool:
        if not value or value == "all": return True
        if key == "client":
            return value.casefold() in {str(x).casefold() for x in (row.get("client_names") or [row.get("client")])}
        return str(row.get(key) or "").casefold() == value.casefold()
    return [row for row in rows if all((
        matches(row, context.dialer, "dialer"), matches(row, context.campaign, "campaign"),
        matches(row, context.client, "client"), matches(row, context.team, "team"),
        matches(row, context.agent, "agent"), matches(row, context.result, "overall_status"),
        matches(row, context.raw_disposition, "raw_disposition"),
        matches(row, context.canonical_disposition, "canonical_disposition"),
        matches(row, context.disposition_resolution_status, "disposition_resolution_status"),
        not context.date_from or (row.get("call_date") or "") >= context.date_from,
        not context.date_to or (row.get("call_date") or "") <= context.date_to,
        not context.q or context.q.casefold() in " ".join(str(row.get(k) or "") for k in ("lead_id", "agent", "client", "campaign", "dialer")).casefold(),
    ))]


def _assistant_overview(rows: list[dict]) -> dict:
    eligible = [row for row in rows if str(row.get("raw_disposition") or "").upper() == "XFER"]
    total = len(eligible)
    scores = [float(row["qa_score"]) for row in eligible if row.get("qa_score") is not None]
    return {
        "calls_analyzed": total,
        "average_score": round(sum(scores) / len(scores), 1) if scores else None,
        "pass_rate": round(sum(row.get("overall_status") == "PASS" for row in eligible) * 100 / total, 1) if total else 0,
        "review_rate": round(sum(row.get("overall_status") == "REVIEW_REQUIRED" for row in eligible) * 100 / total, 1) if total else 0,
    }


def _assistant_group(rows: list[dict], key: str) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for row in rows: groups.setdefault(str(row.get(key) or "Unknown"), []).append(row)
    return [{"name": name, **_assistant_overview(items)} for name, items in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))]


def _redact_transcript(text: str) -> str:
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]", text)
    text = re.sub(r"(?<!\d)(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\d)", "[REDACTED_PHONE]", text)
    text = re.sub(r"(?<!\d)\d{3}-?\d{2}-?\d{4}(?!\d)", "[REDACTED_SSN]", text)
    text = re.sub(r"(?<!\d)\d{12,19}(?!\d)", "[REDACTED_NUMBER]", text)
    return text[:QA_ASSISTANT_MAX_TRANSCRIPT_CHARS]


def _assistant_call_details(evaluation_id: int, include_transcript: bool) -> dict:
    rows = fetch_rows("""SELECT evaluation_id, call_date, agent_name, source_dialer, campaign_id,
        calibration_program, qa_score, overall_status, review_reason, grading_json, transcription_text
        FROM CallEvaluations WHERE evaluation_id=?""", (evaluation_id,))
    if not rows: raise HTTPException(status_code=404, detail="Evaluation not found")
    row = rows[0]
    try: grading = json.loads(row.pop("grading_json") or "{}")
    except (TypeError, json.JSONDecodeError): grading = {}
    transcript = row.pop("transcription_text", "") or ""
    row["criteria"] = [{"criterion_id": x.get("criterion_id") or x.get("key"), "question": x.get("description") or x.get("name"), "status": x.get("status"), "reason": x.get("reason")} for x in grading.get("criteria", []) if isinstance(x, dict)]
    if include_transcript:
        row["redacted_transcript_excerpt"] = _redact_transcript(transcript)
        row["transcript_truncated"] = len(transcript) > QA_ASSISTANT_MAX_TRANSCRIPT_CHARS
    return row


def _assistant_tool_result(question: str, context: AssistantContext, viewer: str) -> tuple[str, dict, list[dict]]:
    rows, lowered = _assistant_rows(context), question.casefold()
    sources = [{"type": "dashboard_filter", "dialer": context.dialer, "campaign": context.campaign,
                "date_from": context.date_from or None, "date_to": context.date_to or None,
                "calls_analyzed": len(rows)}]
    if context.evaluation_id and any(x in lowered for x in ("call", "evaluation", "explain", "summarize")):
        include_transcript = viewer != "anonymous" and "call" in lowered and "summar" in lowered
        data = _assistant_call_details(context.evaluation_id, include_transcript)
        return ("get_transcript" if include_transcript else "get_evaluation_details", data,
                [{"type": "evaluation", "evaluation_id": context.evaluation_id}])
    if any(x in lowered for x in ("scorecard", "question", "failing")):
        return "get_top_scorecard_failures", {"items": _scorecard_summary(rows)[:10], "calls_analyzed": len(rows)}, sources
    if "agent" in lowered: return "get_agent_performance", {"items": _assistant_group(rows, "agent")[:10]}, sources
    if "campaign" in lowered: return "get_campaign_performance", {"items": _assistant_group(rows, "campaign")[:10]}, sources
    if "disposition" in lowered or "xfer" in lowered: return "get_disposition_summary", {"items": _assistant_group(rows, "canonical_disposition")}, sources
    if "calibration" in lowered: return "get_calibration_summary", {"items": _dialer_calibration_summary(rows)}, sources
    if any(x in lowered for x in ("compare", "dialer", "red", "green", "blue")):
        return "compare_dialers", {"items": _assistant_group(rows, "dialer")}, sources
    if "review" in lowered:
        review = [row for row in rows if row.get("overall_status") == "REVIEW_REQUIRED"]
        return "get_review_required_calls", {"count": len(review), "agents": _assistant_group(review, "agent")[:10]}, sources
    return "get_overview_metrics", _assistant_overview(rows), sources


def _assistant_fallback(tool: str, data: dict) -> str:
    if tool == "get_overview_metrics":
        return f"I analyzed {data['calls_analyzed']} eligible calls. Average QA score: {data['average_score'] if data['average_score'] is not None else 'unavailable'}%; pass rate: {data['pass_rate']}%; review rate: {data['review_rate']}%."
    if tool == "get_top_scorecard_failures":
        items = data.get("items", [])[:5]
        return "Top problem areas: " + "; ".join(f"{x['question']} ({x['percent']}%, {x['count']} calls)" for x in items) if items else "No scored criteria are available for the current filters."
    if tool in {"get_evaluation_details", "get_transcript"}:
        failed = [x for x in data.get("criteria", []) if str(x.get("status", "")).casefold() != "pass"]
        return f"Evaluation {data['evaluation_id']} is {data.get('overall_status') or 'unscored'} with a QA score of {data.get('qa_score') if data.get('qa_score') is not None else 'unavailable'}. {len(failed)} scorecard item(s) need attention."
    items = data.get("items") or data.get("agents") or []
    return "; ".join(f"{x.get('name', 'Unknown')}: {x.get('calls_analyzed', 0)} calls, {x.get('pass_rate', 0)}% pass, {x.get('review_rate', 0)}% review" for x in items[:5]) or "No matching data is available for the current filters."


@app.post("/api/v1/assistant/chat")
def assistant_chat(request: AssistantChatRequest, viewer: str = Depends(require_dashboard_access)):
    if not QA_ASSISTANT_ENABLED: raise HTTPException(status_code=503, detail="QA Assistant is disabled")
    tool, data, sources = _assistant_tool_result(request.question, request.context, viewer)
    answer = _assistant_fallback(tool, data)
    if QA_ASSISTANT_MODEL_ENABLED and OPENAI_API_KEY:
        try:
            from openai import OpenAI
            response = OpenAI(
                api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL,
                timeout=15.0, max_retries=0,
            ).responses.create(
                model=QA_ASSISTANT_MODEL,
                instructions="You are a concise QA analyst. Use only supplied facts. Separate facts from interpretation, state when data is unavailable, and never claim to change data.",
                input=json.dumps({"question": request.question, "context": request.context.model_dump(), "tool": tool, "facts": data, "recent_history": [x.model_dump() for x in request.history[-QA_ASSISTANT_MAX_HISTORY:]]}, default=str),
                max_output_tokens=500,
            )
            if response.output_text.strip(): answer = response.output_text.strip()
        except Exception as exc:
            logging.getLogger(__name__).warning("qa_assistant_model_failed tool=%s error_type=%s", tool, type(exc).__name__)
    logging.getLogger(__name__).info("qa_assistant_answered viewer=%s tool=%s source_count=%d", "anonymous" if viewer == "anonymous" else "authenticated", tool, len(sources))
    return {"conversation_id": request.conversation_id or str(uuid.uuid4()), "answer": answer, "tool": tool, "sources": sources}


@app.get("/api/v1/ingestions", dependencies=[Depends(require_dashboard_access)])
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


@app.post("/api/v1/ingestions/{ingestion_id}/retry", dependencies=[Depends(require_dashboard_access)])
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
@app.post("/api/v1/recordings/upload", dependencies=[Depends(require_dashboard_access)])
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
    result: str | None = Query(default=None, max_length=30),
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
    dimension_predicate = _recording_dimension_predicate(
        dialer=dialer, campaign=campaign, client=client, team=team,
        agent=agent, payout_code=payout_code,
    )
    if dimension_predicate:
        where.append(dimension_predicate)
    if review_status:
        where.append("e.review_status=?")
        params.append(review_status)
    disposition_filters = {
        key: value.casefold() for key, value in (
            ("raw_disposition", raw_disposition),
            ("canonical_disposition", canonical_disposition),
            ("disposition_resolution_status", disposition_resolution_status),
        ) if isinstance(value, str) and value and value != "all"
    }
    if disposition_filters:
        # Include the same stored/legacy values offered by the dropdowns.
        identifiers = sorted({int(row["evaluation_id"]) for row in _dashboard_rows()
                              if all(str(row.get(key) or "").casefold() == value
                                     for key, value in disposition_filters.items())})
        where.append("e.evaluation_id IN (" + ",".join(map(str, identifiers)) + ")" if identifiers else "1=0")
    if call_date:
        where.append("e.call_date=?")
        params.append(call_date)
    if date_from:
        where.append("e.call_date>=?")
        params.append(date_from)
    if date_to:
        where.append("e.call_date<=?")
        params.append(date_to)
    selected_result = result if isinstance(result, str) and result != "all" else grade
    if isinstance(selected_result, str) and selected_result != "all":
        selected_result = selected_result.upper()
        if selected_result == "REVIEW":
            selected_result = "REVIEW_REQUIRED"
        where.append("COALESCE(e.final_result,e.overall_status)=?")
        params.append(selected_result)
    clause = " WHERE " + " AND ".join(where) if where else ""
    base = """ FROM CallEvaluations e
             LEFT JOIN IngestedRecordings r ON r.ingestion_id=(
               SELECT MIN(r2.ingestion_id) FROM IngestedRecordings r2
               WHERE r2.call_group_id=e.call_group_id)"""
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
        for key, aliases in (
            ("raw_disposition", ("raw_disposition", "transfer_status", "disposition")),
            ("canonical_disposition", ("canonical_disposition",)),
            ("disposition_description", ("disposition_description",)),
            ("disposition_resolution_status", ("disposition_resolution_status",)),
            ("disposition_source_table", ("disposition_source_table", "source_table")),
            ("disposition_source_call_id", ("disposition_source_call_id", "source_call_id")),
        ):
            row[key] = row.get(key) or _metadata_value(metadata, *aliases)
        row["disposition_resolution_status"] = row["disposition_resolution_status"] or "LEGACY_UNKNOWN"
        dimensions = _recording_dimensions(row, metadata)
        row.update(source_dialer=dimensions["dialer"], vicidial_system=dimensions["dialer"],
                   campaign_id=dimensions["campaign"], agent_name=dimensions["agent"],
                   user_group=dimensions["team"], client=dimensions["client"],
                   client_names=dimensions["client_names"], payout_code=dimensions["payout_code"])
        identity = (str(row.get("source_dialer") or ""), str(row.get("lead_id") or ""))
        if search:
            row["lead_phone"] = authoritative_matches.get(identity, "***")
        row.pop("routed_campaign_id", None)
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


@app.get("/api/v1/evaluations/{evaluation_id}/segments", dependencies=[Depends(require_dashboard_access)])
def evaluation_segments(evaluation_id: int):
    from speaker_preview import SpeakerPreviews
    previews = SpeakerPreviews()
    if previews.path(evaluation_id).exists():
        text, metadata = previews.load(evaluation_id, lambda _: ('', {}))
        items = []
        for segment in metadata.get('timestamp_segments', []):
            normalized = canonicalize_segments([segment])
            if normalized:
                items.append({**segment, **normalized[0]})
        return {'items': items, 'duration': metadata.get('combined_timeline_seconds', 0), 'speaker_preview': True}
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


@app.get("/api/v1/admin/regrade/capabilities", dependencies=[Depends(require_dashboard_access)])
def regrade_capabilities():
    # Read-only deployment wrappers must override this capability along with
    # their write guard, so the UI never advertises actions the server rejects.
    return {"writes_enabled": True, "reason": ""}


@app.get("/api/v1/admin/regrade", dependencies=[Depends(require_dashboard_access)])
def regrade_status(job_id: int | None = None):
    from timestamp_regrade import regrade_availability
    return {**job_status(job_id), "available_recordings": regrade_availability()}


@app.post("/api/v1/admin/regrade", dependencies=[Depends(require_dashboard_access)])
def start_regrade(request: RegradeStartRequest):
    try:
        return create_regrade_job(request.batch_size, request.sample, request.program, max_recordings=request.max_recordings)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/admin/regrade/{job_id}/action", dependencies=[Depends(require_dashboard_access)])
def regrade_action(job_id: int, request: RegradeActionRequest):
    try:
        return set_job_status(job_id, request.action)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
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


from api.manual_sync import create_manual_sync_router
app.include_router(create_manual_sync_router(require_dashboard_access))


@app.get(
    "/api/v1/evaluations/{evaluation_id}/transcript",
    dependencies=[Depends(require_dashboard_access)],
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


# Register development routes before mounting the React frontend.
from api.failed_calls import create_failed_calls_router
app.include_router(create_failed_calls_router(require_dashboard_access))
from api.development_api import create_development_router
app.include_router(create_development_router(require_dashboard_access))
from api.transfer_workspace import create_transfer_workspace_router
app.include_router(create_transfer_workspace_router(require_dashboard_access, require_reviewer))


# Keep this mount last so the API routes above take precedence. This lets the
# production React build and API run from one origin without a separate proxy.
frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")

