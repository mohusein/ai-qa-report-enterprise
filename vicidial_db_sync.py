"""Continuously discover transferred calls and pull their VICIdial recordings."""
import argparse
import json
import time

from config import (
    ENABLE_VICIDIAL_DB_INGESTION, ENABLE_VICIDIAL_FTP_RECORDINGS,
    VICIDIAL_SOURCE_ROUTES, VICIDIAL_SYNC_INTERVAL_SECONDS,
)
from ingestion.vicidial_connector import VicidialRecordingConnector


def sync_all() -> dict:
    connectors = (
        [VicidialRecordingConnector(source, route) for source, route in VICIDIAL_SOURCE_ROUTES.items()]
        if ENABLE_VICIDIAL_FTP_RECORDINGS else [VicidialRecordingConnector()]
    )
    results = {}
    for connector in connectors:
        try:
            results[connector.source_name] = connector.sync_once()
        except Exception as exc:
            results[connector.source_name] = {
                "status": "error", "error": f"{type(exc).__name__}: dialer sync failed"
            }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    if not args.scheduled:
        print(json.dumps(sync_all(), indent=2))
    else:
        while True:
            if ENABLE_VICIDIAL_DB_INGESTION:
                try:
                    print(json.dumps(sync_all()), flush=True)
                except Exception as exc:
                    print(json.dumps({"status": "error", "error": str(exc)[:1000]}), flush=True)
            time.sleep(VICIDIAL_SYNC_INTERVAL_SECONDS)
