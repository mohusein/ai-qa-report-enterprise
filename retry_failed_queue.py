"""Return failed queue jobs to downloaded state with a fresh retry budget."""
from db import get_connection, init_db, utc_now


if __name__ == "__main__":
    init_db()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """UPDATE IngestedRecordings
               SET status='queued', processing_attempts=0, last_error=NULL,
                   updated_at=?
               WHERE status IN ('failed','process_failed')""",
            (utc_now(),),
        )
        conn.commit()
        print(f"Requeued failed jobs: {cursor.rowcount}")
    finally:
        conn.close()
