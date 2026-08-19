"""Continuously discover transferred calls and pull their VICIdial recordings."""
import argparse
import json
import time

from config import ENABLE_VICIDIAL_DB_INGESTION, VICIDIAL_SYNC_INTERVAL_SECONDS
from ingestion.vicidial_connector import VicidialRecordingConnector


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    connector = VicidialRecordingConnector()
    if not args.scheduled:
        print(json.dumps(connector.sync_once(), indent=2))
    else:
        while True:
            if ENABLE_VICIDIAL_DB_INGESTION:
                try:
                    print(json.dumps(connector.sync_once()), flush=True)
                except Exception as exc:
                    print(json.dumps({"status": "error", "error": str(exc)[:1000]}), flush=True)
            time.sleep(VICIDIAL_SYNC_INTERVAL_SECONDS)
