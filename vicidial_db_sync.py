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


def _log(event: str, **fields) -> None:
    """Emit operational metadata only; never include credentials or call data."""
    print(json.dumps({
        "event": event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **fields,
    }, default=str), flush=True)


@contextmanager
def sync_lock():
    INGEST_DIR.mkdir(parents=True, exist_ok=True)
    descriptor = None
    try:
        import fcntl

        descriptor = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.ftruncate(descriptor, 0)
        os.write(descriptor, str(os.getpid()).encode())
    except (BlockingIOError, PermissionError):
        if descriptor is not None:
            os.close(descriptor)
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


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
            _log("vicidial_sync_skipped", reason="already_running")
            return {"status": "already_running"}
        _log("vicidial_sync_started", connector_count=len(connectors), limit=limit)
        health = read_health()
        results = {}
        for connector in connectors:
            started = datetime.now(timezone.utc).isoformat()
            _log("vicidial_connector_started", source=connector.source_name)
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
                _log("vicidial_connector_finished", source=connector.source_name, **{
                    key: int(stats.get(key, 0)) for key in (
                        "observed", "attempted", "downloaded", "skipped",
                        "disposition_excluded", "failed",
                    )
                })
            except Exception as exc:
                error_code = (
                    exc.args[0]
                    if getattr(exc, "args", None) and isinstance(exc.args[0], int)
                    else None
                )
                error_summary = f"{type(exc).__name__}: dialer sync failed"
                if error_code is not None:
                    error_summary += f" (code={error_code})"
                results[connector.source_name] = {
                    "status": "error", "error": error_summary,
                }
                health[connector.source_name] = {
                    **health.get(connector.source_name, {}),
                    "database_status": "error", "recording_server_status": "unknown",
                    "last_attempt": started, "error": error_summary,
                }
                _log(
                    "vicidial_connector_failed",
                    source=connector.source_name,
                    reason=error_summary,
                )
            _save_health(health)
        try:
            from ingestion.agent_correlation import repair_agent_correlations

            results["agent_correlation"] = repair_agent_correlations(limit=50)
        except Exception as exc:
            results["agent_correlation"] = {
                "status": "error", "error": f"{type(exc).__name__}: agent repair failed"
            }
        connector_results = [value for key, value in results.items() if key != "agent_correlation"]
        summary = {
            key: sum(int(item.get(key, 0)) for item in connector_results)
            for key in ("observed", "attempted", "downloaded", "skipped", "failed")
        }
        summary["connectors_failed"] = sum(
            item.get("status") == "error" for item in connector_results
        )
        results["summary"] = summary
        _log("vicidial_sync_finished", **summary)
        return results


def scheduled_sync_delay(result: dict, limit: int | None = None) -> float:
    """Drain a full successful download batch promptly; back off on errors/idle."""
    from config import VICIDIAL_MAX_DOWNLOADS_PER_RUN
    batch_limit = max(1, limit or VICIDIAL_MAX_DOWNLOADS_PER_RUN)
    full_batch = any(
        isinstance(value, dict) and key not in {"summary", "agent_correlation"}
        and value.get("downloaded", 0) >= batch_limit and not value.get("failed", 0)
        for key, value in result.items()
    )
    return 1.0 if full_batch else VICIDIAL_SYNC_INTERVAL_SECONDS


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.scheduled and args.once:
        parser.error("--scheduled and --once are mutually exclusive")
    if not ENABLE_VICIDIAL_DB_INGESTION:
        _log("vicidial_sync_disabled", reason="ENABLE_VICIDIAL_DB_INGESTION=false")
        raise SystemExit(3)
    if not args.scheduled:
        result = sync_all(args.limit)
        print(json.dumps(result, indent=2))
        raise SystemExit(1 if result.get("summary", {}).get("connectors_failed") else 0)
    else:
        while True:
            result = {}
            try:
                result = sync_all(args.limit)
                print(json.dumps(result), flush=True)
            except Exception as exc:
                _log("vicidial_sync_failed", reason=f"{type(exc).__name__}: sync cycle failed")
            time.sleep(scheduled_sync_delay(result, args.limit))
