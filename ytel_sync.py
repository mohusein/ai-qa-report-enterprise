import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from config import (
    ENABLE_YTEL_INGESTION, YTEL_SYNC_HOUR, YTEL_SYNC_INTERVAL_SECONDS,
    YTEL_SYNC_MINUTE, YTEL_SYNC_TIMEZONE,
)
from ingestion.ytel_connector import YtelRecordingConnector


def next_scheduled_run(
    now: datetime,
    *,
    hour: int = YTEL_SYNC_HOUR,
    minute: int = YTEL_SYNC_MINUTE,
    timezone_name: str = YTEL_SYNC_TIMEZONE,
) -> datetime:
    zone = ZoneInfo(timezone_name)
    local_now = now.astimezone(zone)
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate


def run_sync():
    if ENABLE_YTEL_INGESTION:
        try:
            print(json.dumps(YtelRecordingConnector().sync_once()), flush=True)
        except Exception as exc:
            print(json.dumps({"error": str(exc)}), flush=True)
    else:
        print(json.dumps({"status": "disabled"}), flush=True)


def run_scheduled():
    # Catch up immediately after a restart or deployment. The connector is
    # idempotent, so recordings already observed by an earlier run are skipped.
    run_sync()
    while True:
        scheduled = next_scheduled_run(datetime.now(timezone.utc))
        print(json.dumps({
            "status": "scheduled",
            "next_run": scheduled.isoformat(),
            "timezone": YTEL_SYNC_TIMEZONE,
        }), flush=True)
        time.sleep(max(1, (scheduled - datetime.now(timezone.utc)).total_seconds()))
        run_sync()


def main():
    parser = argparse.ArgumentParser(description="Pull approved IDR recordings from Ytel.")
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    if args.scheduled:
        run_scheduled()
        return
    while True:
        run_sync()
        if not args.continuous:
            break
        time.sleep(YTEL_SYNC_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
