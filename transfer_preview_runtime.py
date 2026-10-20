"""Separate real-call UI workspace: production reads and unsaved model analysis."""
from fastapi import FastAPI
import os
os.environ.setdefault('TRANSFER_QA_REPORT_URL', 'http://qa-speed-transfer-20261019t230210z:8505/api/v1/transfer-qa')
from api.main import app as dashboard, require_dashboard_access, require_reviewer
from transfer_workspace import create_transfer_workspace_router
import ingestion.call_grouping as deployed_grouping
import config
if not hasattr(config, "GRADING_MAX_ATTEMPTS"):
    config.GRADING_MAX_ATTEMPTS = 3  # Older image; no grading worker runs here.
from transfer_grouping import combined_group_transcript

# The older deployed grouping reader updates cached timelines. The current
# reader computes the complete timeline in memory, suitable for read-only QA.
deployed_grouping.combined_group_transcript = combined_group_transcript

app = FastAPI(title="Transfer QA development workspace")
# Reuse the deployed authentication, playback tokens, and call access rules.
# Do not run the dashboard's startup migrations or any worker.
paths = {
    "/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/auth/me",
    "/api/v1/calls", "/api/v1/evaluations/{evaluation_id}",
    "/api/v1/evaluations/{evaluation_id}/transcript",
    "/api/v1/recordings/{ingestion_id}/audio",
}
for route in dashboard.routes:
    if getattr(route, "path", None) in paths:
        app.router.routes.append(route)
app.include_router(create_transfer_workspace_router(require_dashboard_access, require_reviewer))


@app.get("/health")
def health():
    from db import get_connection
    conn = get_connection()
    try:
        readonly = conn.execute("SHOW transaction_read_only").fetchone()[0]
        return {"status": "ok" if readonly == "on" else "unsafe", "database_read_only": readonly == "on"}
    finally:
        conn.close()
