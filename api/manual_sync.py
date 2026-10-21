"""Run an authenticated intake sync without changing the dashboard's DB session."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from config import INGEST_DIR
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

RESULT_PREFIX = 'QA_MANUAL_SYNC_RESULT='


class ManualSyncRequest(BaseModel):
    limit: int = Field(default=5, ge=1, le=25)


def check_sync_storage() -> None:
    """Fail before contacting dialers when the intake mount cannot persist files."""
    try:
        INGEST_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=INGEST_DIR) as probe:
            probe.write(b'QA intake storage check\n')
            probe.flush()
    except OSError as exc:
        raise HTTPException(
            503,
            'Recording storage is not writable or has no free space. An administrator must '
            'configure a writable intake volume before Sync now can run. '
            'Refresh status only checks health; it cannot repair storage permissions.',
        ) from exc


def run_manual_sync(limit: int) -> dict:
    check_sync_storage()
    environment = os.environ.copy()
    # Only this child may write intake records. The dashboard stays read-only.
    environment['PGOPTIONS'] = '-c default_transaction_read_only=off'
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'api.manual_sync', '--run', str(limit)],
            cwd=str(Path(__file__).resolve().parents[1]), env=environment,
            capture_output=True, text=True, timeout=240, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, 'Sync took too long. Refresh connector health before retrying; some recordings may already have synced.') from exc
    if result.returncode == 0:
        for line in reversed(result.stdout.splitlines()):
            if line.startswith(RESULT_PREFIX):
                try:
                    data = json.loads(line[len(RESULT_PREFIX):])
                    if isinstance(data, dict):
                        return data
                except ValueError:
                    break
    raise HTTPException(503, 'The sync process failed. Check the server sync logs and connector health before retrying.')


def create_manual_sync_router(require_access: Callable) -> APIRouter:
    router = APIRouter()

    @router.post('/api/v1/connectors/sync')
    def sync(request: ManualSyncRequest, viewer: str = Depends(require_access)) -> dict:
        if viewer == 'anonymous':
            raise HTTPException(403, 'Sign in to synchronize recordings.')
        return run_manual_sync(request.limit)

    return router


def _run_child(limit: int) -> None:
    import db

    # The deployed schema already exists. Manual intake must not run migrations
    # or historical grade/disposition backfills as a side effect of a button.
    def check_database():
        connection = db.get_connection()
        try:
            connection.execute('SELECT 1 AS ready').fetchone()
        finally:
            connection.close()

    db.init_db = check_database
    from vicidial_db_sync import sync_all
    print(RESULT_PREFIX + json.dumps(sync_all(limit)), flush=True)


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--run':
        raise SystemExit('Use --run LIMIT')
    value = int(sys.argv[2])
    if not 1 <= value <= 25:
        raise SystemExit('LIMIT must be between 1 and 25')
    _run_child(value)
