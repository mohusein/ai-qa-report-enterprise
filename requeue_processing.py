"""Return expired processing leases to the queue without interrupting live work."""
from config import INGESTION_WORKER_STALE_MINUTES
from db import get_connection, init_db, recover_stale_processing


def requeue_interrupted_processing(stale_minutes: int = INGESTION_WORKER_STALE_MINUTES) -> int:
    if stale_minutes <= 0:
        raise ValueError("stale_minutes must be positive")
    init_db()
    conn = get_connection()
    try:
        return recover_stale_processing(conn, stale_minutes)
    finally:
        conn.close()


if __name__ == "__main__":
    print(f"Requeued: {requeue_interrupted_processing()}")
