"""Continuously discover transferred calls and pull their VICIdial recordings."""
import argparse
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import (
    ENABLE_VICIDIAL_DB_INGESTION, ENABLE_VICIDIAL_FTP_RECORDINGS,
    INGEST_DIR, VICIDIAL_SOURCE_ROUTES, VICIDIAL_SYNC_INTERVAL_SECONDS,
)
from ingestion.vicidial_connector import VicidialRecordingConnector


HEALTH_FILE = INGEST_DIR / "vicidial-connector-health.json"
LOCK_FILE = INGEST_DIR / ".vicidial-sync.lock"


@contextmanager
def sync_lock():
    INGEST_DIR.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
    except FileExistsError:
        yield False
        return
    try:
        yield True
    finally:
        LOCK_FILE.unlink(missing_ok=True)


def _save_health(health: dict) -> None:
    temporary = HEALTH_FILE.with_suffix(".json.part")
    temporary.write_text(json.dumps(health), encoding="utf-8")
    os.replace(temporary, HEALTH_FILE)


def read_health() -> dict:
    try:
        return json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def sync_all(limit: int | None = None) -> dict:
    connectors = (
        [VicidialRecordingConnector(source, route, limit) for source, route in VICIDIAL_SOURCE_ROUTES.items()
         if route.get("enabled", True)]
        if ENABLE_VICIDIAL_FTP_RECORDINGS else [VicidialRecordingConnector()]
    )
    with sync_lock() as acquired:
        if not acquired:
            return {"status": "already_running"}
        health = read_health()
        results = {}
        for connector in connectors:
            started = datetime.now(timezone.utc).isoformat()
            try:
                stats = connector.sync_once()
                route = connector.route or {}
                ftp_configured = bool(route.get("ftp_username") and route.get("ftp_password"))
                results[connector.source_name] = stats
                health[connector.source_name] = {
                    "database_status": "ok",
                    "recording_server_status": "ok" if not stats.get("failed") else "degraded",
                    "ftp_status": "configured" if ftp_configured else "missing_credentials",
                    "last_successful_sync": started, **stats,
                }
            except Exception as exc:
                results[connector.source_name] = {
                    "status": "error", "error": f"{type(exc).__name__}: dialer sync failed"
                }
                health[connector.source_name] = {
                    **health.get(connector.source_name, {}),
                    "database_status": "error", "recording_server_status": "unknown",
                    "last_attempt": started, "error": f"{type(exc).__name__}: dialer sync failed",
                }
            _save_health(health)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if not args.scheduled:
        print(json.dumps(sync_all(args.limit), indent=2))
    else:
        while True:
            if ENABLE_VICIDIAL_DB_INGESTION:
                try:
                    print(json.dumps(sync_all(args.limit)), flush=True)
                except Exception as exc:
                    print(json.dumps({"status": "error", "error": str(exc)[:1000]}), flush=True)
            else:
                print(json.dumps({
                    "status": "disabled",
                    "reason": "ENABLE_VICIDIAL_DB_INGESTION=false",
                }), flush=True)
            time.sleep(VICIDIAL_SYNC_INTERVAL_SECONDS)
