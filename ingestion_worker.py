"""Process the durable recording queue once or continuously."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import time

from config import (
    DATABASE_URL, INGESTION_WORKER_CONCURRENCY, INGESTION_WORKER_POLL_SECONDS,
)
from ingestion.worker import process_downloaded_batch


def effective_concurrency(requested: int) -> int:
    """PostgreSQL supports parallel claims; SQLite intentionally stays serial."""
    is_postgres = DATABASE_URL.startswith(("postgresql://", "postgres://"))
    return max(1, requested) if is_postgres else 1


def run_continuous_worker(worker_number: int) -> None:
    while True:
        # Each worker claims exactly one recording/group so work is distributed
        # fairly across the pool and interrupted jobs remain recoverable.
        stats = process_downloaded_batch(limit=1)
        stats["worker"] = worker_number
        print(json.dumps(stats), flush=True)
        if stats["selected"] == 0 and stats["groups_graded"] == 0:
            time.sleep(INGESTION_WORKER_POLL_SECONDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--continuous", action="store_true")
    args = parser.parse_args()
    if not args.continuous:
        print(json.dumps(process_downloaded_batch()), flush=True)
    else:
        concurrency = effective_concurrency(INGESTION_WORKER_CONCURRENCY)
        print(json.dumps({"worker_concurrency": concurrency}), flush=True)
        with ThreadPoolExecutor(
            max_workers=concurrency, thread_name_prefix="ingestion"
        ) as executor:
            futures = [
                executor.submit(run_continuous_worker, number)
                for number in range(1, concurrency + 1)
            ]
            for future in futures:
                future.result()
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



