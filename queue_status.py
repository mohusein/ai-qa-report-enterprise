"""Read-only aggregate diagnostics; never starts workers or calls providers."""
import json
from db import get_connection, utc_now


def queue_snapshot(conn, max_attempts, now):
    def counts(sql):
        return [dict(row) for row in conn.execute(sql).fetchall()]

    return {
        'recordings': counts('SELECT source,status,COUNT(*) AS count FROM IngestedRecordings GROUP BY source,status'),
        'groups': counts('SELECT group_status,COUNT(*) AS count FROM CallGroups GROUP BY group_status'),
        'evaluations': counts('SELECT final_result,grading_status,regrade_status,COUNT(*) AS count FROM CallEvaluations GROUP BY final_result,grading_status,regrade_status'),
        'eligible_transcription': conn.execute(
            """SELECT COUNT(*) FROM IngestedRecordings
               WHERE status IN ('queued','failed','downloaded','process_failed')
                 AND COALESCE(processing_attempts,0) < ?
                 AND COALESCE(transcription_status,'') NOT IN ('completed','permanent_failed')
                 AND local_path IS NOT NULL AND TRIM(local_path) <> ''
                 AND (next_attempt_at IS NULL OR next_attempt_at <= ?)""",
            (max_attempts, now),
        ).fetchone()[0],
        'worker_state': 'unknown: database counts do not establish service liveness',
    }


def main():
    from config import INGESTION_WORKER_MAX_ATTEMPTS
    conn = get_connection()
    try:
        if conn.backend == 'postgres':
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        else:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
        print(json.dumps(queue_snapshot(conn, INGESTION_WORKER_MAX_ATTEMPTS, utc_now())))
    finally:
        conn.rollback()
        conn.close()


if __name__ == '__main__':
    main()
