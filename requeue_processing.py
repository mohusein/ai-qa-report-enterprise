"""Return interrupted processing leases to the durable queue."""
from db import get_connection, init_db, utc_now


if __name__ == "__main__":
    init_db()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """UPDATE FIngestedRecordings
               SET status='queued', last_error=NULL, updated_at=?
               WHERE status IN ('transcribing','processing')""",
            (utc_now(),),
        )
        conn.commit()
        print(f"Requeued: {cursor.rowcount}")
    finally:
        conn.close()
