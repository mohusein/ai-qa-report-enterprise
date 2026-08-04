"""Re-evaluate stored, unreviewed transcripts with the current rubric."""
from __future__ import annotations

import json

from db import get_connection, init_db, save_evaluation
from engine import QAEngine


def regrade_reports() -> dict[str, int]:
    init_db()
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT *
        FROM CallEvaluations
        WHERE transcription_text IS NOT NULL
          AND transcription_text <> ''
          AND review_status IN ('pending', 'needs_review')
        ORDER BY evaluation_id
        """
    ).fetchall()
    engine = QAEngine()
    stats = {"selected": len(rows), "completed": 0, "failed": 0}
    try:
        for row in rows:
            metadata = {
                "agent_name": row["agent_name"],
                "duration": row["duration_seconds"],
                "hangup": row["hangup_source"],
                "transfer_ext": row["transfer_destination"],
                "lead_phone": row["lead_phone"],
                "call_date": row["call_date"],
                "loan_hint": row["detected_loan_type"],
            }
            try:
                analysis = engine.evaluate_call(row["transcription_text"], metadata)
                save_evaluation(
                    conn, row["call_uuid"], metadata,
                    row["transcription_text"], analysis,
                )
                stats["completed"] += 1
                print(
                    f"Regraded {row['evaluation_id']}: "
                    f"{analysis.get('score')}/100 "
                    f"({analysis.get('rubric_version')})"
                )
            except Exception as exc:
                stats["failed"] += 1
                print(f"Failed {row['evaluation_id']}: {str(exc)[:500]}")
    finally:
        conn.close()
    return stats


if __name__ == "__main__":
    print(json.dumps(regrade_reports(), indent=2))
