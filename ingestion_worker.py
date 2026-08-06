"""Process the durable recording queue once or continuously."""
import argparse
import json
import time

from config import INGESTION_WORKER_POLL_SECONDS
from ingestion.worker import process_downloaded_batch


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--continuous", action="store_true")
    args = parser.parse_args()
    while True:
        # Continuous workers claim one call at a time. This keeps queue status
        # accurate and makes interrupted work immediately recoverable.
        # limit parameter was updated to 3 instead of 1
        stats = process_downloaded_batch(limit=3) if args.continuous else process_downloaded_batch()
        print(json.dumps(stats), flush=True)
        if not args.continuous:
            break
        if stats["selected"] == 0:
            time.sleep(INGESTION_WORKER_POLL_SECONDS)



