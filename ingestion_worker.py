"""Drain the durable queue with independent, bounded processing pools."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import threading
import signal

from config import (
    DATABASE_URL, INGESTION_WORKER_CONCURRENCY, INGESTION_WORKER_POLL_SECONDS,
    INGESTION_GRADING_CONCURRENCY,
)
from db import init_db
from ingestion.worker import process_downloaded_batch
from timestamp_regrade import process_regrade_batch


def effective_concurrency(requested: int) -> int:
    """PostgreSQL supports parallel claims; SQLite intentionally stays serial."""
    is_postgres = DATABASE_URL.startswith(("postgresql://", "postgres://"))
    return max(1, requested) if is_postgres else 1


def run_continuous_worker(worker_number: int, stage: str = "all", stop_event=None) -> None:
    stop_event = stop_event if stop_event is not None else threading.Event()
    stages = ("all", "regrade") if stage == "all" else (stage,)
    while not stop_event.is_set():
        worked = False
        for current in stages:
            if stop_event.is_set():
                break
            try:
                if current == "regrade":
                    stats = process_regrade_batch(limit=1)
                    worked |= stats["selected"] > 0
                else:
                    stats = process_downloaded_batch(limit=1, stage=current, initialize=False)
                    worked |= any(stats.get(key, 0) for key in (
                        "selected", "groups_graded", "groups_failed", "requeued", "backups_selected"
                    ))
                print(json.dumps({**stats, "worker": worker_number, "stage": current}), flush=True)
            except Exception as exc:
                # Do not permanently shrink the pool or expose private error messages.
                print(json.dumps({"event": "worker_cycle_failed", "worker": worker_number,
                                  "stage": current, "error_type": type(exc).__name__}), flush=True)
        if not worked:
            stop_event.wait(max(0.1, INGESTION_WORKER_POLL_SECONDS))


def run_worker_pool(stop_event=None) -> None:
    init_db()  # Schema migrations once at startup, never per recording/thread.
    stop_event = stop_event if stop_event is not None else threading.Event()
    if DATABASE_URL.startswith(("postgresql://", "postgres://")):
        stages = (["transcription"] * effective_concurrency(INGESTION_WORKER_CONCURRENCY)
                  + ["grading"] * effective_concurrency(INGESTION_GRADING_CONCURRENCY)
                  + ["backup", "regrade"])
    else:
        # Keep all database writes serial on SQLite, including regrading.
        stages = ["all"]
    print(json.dumps({"worker_pools": {stage: stages.count(stage) for stage in set(stages)}}), flush=True)
    try:
        with ThreadPoolExecutor(max_workers=len(stages), thread_name_prefix="ingestion") as executor:
            futures = [executor.submit(run_continuous_worker,
                                       number, stage, stop_event)
                       for number, stage in enumerate(stages, 1)]
            try:
                for future in as_completed(futures):
                    future.result()
            finally:
                stop_event.set()
    finally:
        stop_event.set()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--continuous", action="store_true")
    args = parser.parse_args()
    if not args.continuous:
        print(json.dumps(process_downloaded_batch()), flush=True)
    else:
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        run_worker_pool(stop)
