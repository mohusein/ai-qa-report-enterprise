"""Authenticated regrade controls and a dedicated, resumable job runner.

Runs separately from the read-only dashboard. Only explicitly started/resumed
jobs are processed; the ingestion workers and historical jobs remain untouched.
Importing api.main does not execute that application's startup migrations.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

import timestamp_regrade as regrade
from api.main import can_review, require_dashboard_access, require_reviewer
from config import QA_SESSION_SECRET
from security import verify_session_token

log = logging.getLogger("regrade-controls")


class RegradeRunner:
    def __init__(self, state_path: Path):
        self.path = state_path
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.error = ""
        self.ids = set(json.loads(state_path.read_text()) if state_path.exists() else [])
        self.suspension_path = state_path.with_suffix(".suspended.json")
        self.suspended = (json.loads(self.suspension_path.read_text()) if self.suspension_path.exists()
                          else os.getenv("REGRADE_START_SUSPENDED", "false").lower() == "true")

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".next")
        temporary.write_text(json.dumps(sorted(self.ids)))
        temporary.replace(self.path)
        temporary = self.suspension_path.with_suffix(".next")
        temporary.write_text(json.dumps(self.suspended))
        temporary.replace(self.suspension_path)

    def register(self, job_id):
        self.ids.add(int(job_id))
        self.persist()
        self.wake.set()

    def start(self):
        self.persist()
        # A restarted runner owns these jobs exclusively. Recover its interrupted
        # item immediately rather than waiting for the generic lease timeout.
        conn = regrade.get_connection()
        try:
            for job_id in self.ids if not self.suspended else []:
                conn.execute("UPDATE RegradeItems SET status='queued',updated_at=? WHERE job_id=? AND status='processing' AND EXISTS (SELECT 1 FROM RegradeJobs j WHERE j.job_id=RegradeItems.job_id AND j.status IN ('running','paused'))", (regrade.utc_now(), job_id))
            conn.commit()
        finally:
            conn.close()
        self.thread = threading.Thread(target=self.run, name="timestamp-regrade", daemon=True)
        self.thread.start()

    @property
    def ready(self):
        return bool(self.thread and self.thread.is_alive() and not self.error)

    def run(self):
        while not self.stop.is_set():
            try:
                if self.suspended:
                    self.wake.wait(2)
                    self.wake.clear()
                    continue
                with self.lock:
                    ids = sorted(self.ids)
                ran = False
                for job_id in ids:
                    if self.stop.is_set():
                        return
                    if regrade.job_status(job_id).get("status") == "running":
                        regrade.process_regrade_batch(limit=1, job_id=job_id)
                        ran = True
                        break
                self.error = ""
                if not ran:
                    self.wake.wait(2)
                    self.wake.clear()
            except Exception:
                log.exception("Regrade runner could not process its queue")
                self.error = "The regrade runner encountered an error. Check the service logs."
                self.stop.wait(5)

    def create(self, batch_size, sample, program, max_recordings=None):
        with self.lock:
            available = regrade.regrade_availability(program)
            if max_recordings is not None and not 1 <= max_recordings <= available:
                if available == 0:
                    raise ValueError("No calls are currently available to regrade. Calls reserved by active jobs are excluded.")
                raise ValueError(f"Number to regrade must be from 1 to {available} currently available calls.")
            for job_id in sorted(self.ids, reverse=True):
                current = regrade.job_status(job_id)
                if current.get("status") in {"running", "paused"}:
                    return {**current, "already_running": True}
            if available == 0:
                raise ValueError("No calls are currently available to regrade.")
            result = regrade.create_regrade_job(batch_size, sample, program, max_recordings=max_recordings)
            try:
                self.suspended = False
                self.register(result["job_id"])
            except Exception:
                if result["status"] == "running":
                    regrade.set_job_status(result["job_id"], "pause")
                raise
            return regrade.job_status(result["job_id"])

    def action(self, job_id, action):
        with self.lock:
            regrade.set_job_status(job_id, action)
            if self.suspended and action in {"stop", "resume"}:
                conn = regrade.get_connection()
                try:
                    now = regrade.utc_now()
                    conn.execute("UPDATE RegradeItems SET status=?,completed_at=?,updated_at=? WHERE job_id=? AND status='processing'", ("cancelled" if action == "stop" else "queued", now if action == "stop" else None, now, job_id))
                    conn.commit()
                finally:
                    conn.close()
            if action in {"resume", "retry_failed"}:
                self.suspended = False
            self.register(job_id)
            return regrade.job_status(job_id)


runner = RegradeRunner(Path(os.getenv("REGRADE_STATE_PATH", "/run/regrade-state/jobs.json")))


@asynccontextmanager
async def lifespan(app):
    # Verify the required existing tables without running schema initialization.
    regrade.job_status()
    runner.start()
    yield
    runner.stop.set()
    runner.wake.set()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)


class StartRequest(BaseModel):
    batch_size: int = Field(default=10, ge=1, le=100)
    sample: bool = True
    program: str | None = Field(default=None, max_length=20)
    max_recordings: int | None = Field(default=None, ge=1, strict=True)


class ActionRequest(BaseModel):
    action: str = Field(pattern="^(pause|resume|retry_failed|stop)$")


def write_access(request: Request, username: str = Depends(require_reviewer)):
    if request.headers.get("origin") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Same-origin request required")
    return username


@app.get("/health")
def health():
    if not runner.ready:
        raise HTTPException(503, runner.error or "Regrade runner is not ready")
    return {"status": "ok", "runner_ready": True}


@app.get("/api/v1/admin/regrade/capabilities", dependencies=[Depends(require_dashboard_access)])
def capabilities(qa_session: str = Cookie(default="")):
    user = verify_session_token(qa_session, QA_SESSION_SECRET)
    permitted = bool(user and can_review(user))
    return {"writes_enabled": permitted,
            "authentication_required": not user, "runner_ready": runner.ready,
            "runner_suspended": runner.suspended,
            "reason": (runner.error if permitted else "Sign in with your QA reviewer account to run regrading.")}


@app.get("/api/v1/admin/regrade", dependencies=[Depends(require_dashboard_access)])
def status(job_id: int | None = None):
    result = regrade.job_status(job_id)
    result["runner_ready"] = runner.ready
    result["runner_suspended"] = runner.suspended
    result["available_recordings"] = regrade.regrade_availability()
    if runner.error:
        result["runner_error"] = runner.error
    return result


@app.post("/api/v1/admin/regrade", dependencies=[Depends(write_access)])
def start(request: StartRequest):
    if not runner.ready:
        raise HTTPException(503, runner.error or "The regrade runner is not ready")
    try:
        return runner.create(request.batch_size, request.sample, request.program, request.max_recordings)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/v1/admin/regrade/{job_id}/action", dependencies=[Depends(write_access)])
def action(job_id: int, request: ActionRequest):
    if request.action not in {"pause", "stop"} and not runner.ready:
        raise HTTPException(503, runner.error or "The regrade runner is not ready")
    try:
        return runner.action(job_id, request.action)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
