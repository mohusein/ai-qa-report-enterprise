"""Return interrupted processing leases to the durable queue."""
from db import get_connection, init_db, utc_now


if __name__ == "__main__":
    init_db()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """UPDATE IngestedRecordings
               SET status='downloaded', last_error=NULL, updated_at=?
               WHERE status='processing'""",
            (utc_now(),),
        )
        conn.commit()
        print(f"Requeued: {cursor.rowcount}")
    finally:
        conn.close()
