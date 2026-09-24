"""Print recent queue failures without exposing transcript content."""
from db import get_connection


if __name__ == "__main__":
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT ingestion_id, filename, status, processing_attempts, last_error
               FROM IngestedRecordings WHERE last_error IS NOT NULL
               ORDER BY updated_at DESC LIMIT 10"""
        ).fetchall()
        for row in rows:
            print(f"{row[0]} | {row[1]} | {row[2]} | attempts={row[3]}")
            print(str(row[4])[:1000])
    finally:
        conn.close()
