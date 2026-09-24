"""Print compact queue and evaluation counts for operations."""
from db import get_connection, init_db


if __name__ == "__main__":
    init_db()
    conn = get_connection()
    try:
        for row in conn.execute(
            "SELECT status, COUNT(*) FROM IngestedRecordings GROUP BY status"
        ).fetchall():
            print(f"{row[0]}: {row[1]}")
        evaluations = conn.execute("SELECT COUNT(*) FROM CallEvaluations").fetchone()[0]
        print(f"evaluations: {evaluations}")
    finally:
        conn.close()
