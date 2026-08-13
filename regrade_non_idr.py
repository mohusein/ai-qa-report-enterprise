"""Re-evaluate stored non-IDR calls with the current classification and rubric."""
from __future__ import annotations

import json

from db import get_connection, init_db
from ingestion.call_grouping import combined_group_transcript
from non_idr_service import run_non_idr_shadow


def regrade_non_idr() -> dict[str, int]:
    init_db()
    conn = get_connection()
    rows = conn.execute(
        """SELECT e.*, n.call_group_id AS non_idr_call_group_id
           FROM NonIDRScriptEvaluations n
           JOIN CallEvaluations e ON e.evaluation_id=n.evaluation_id
           WHERE e.transcription_text IS NOT NULL
             AND e.transcription_text <> ''
           ORDER BY e.evaluation_id"""
    ).fetchall()
    stats = {"selected": len(rows), "completed": 0, "failed": 0}
    try:
        for row in rows:
            transcript = row["transcription_text"]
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
                if row["call_group_id"]:
                    grouped_transcript, _, grouped_metadata = combined_group_transcript(
                        conn, row["call_group_id"]
                    )
                    transcript = grouped_transcript or transcript
                    metadata.update(grouped_metadata)
                official_result = json.loads(row["grading_json"] or "{}")
                result = run_non_idr_shadow(
                    conn,
                    evaluation_id=row["evaluation_id"],
                    call_group_id=row["non_idr_call_group_id"],
                    transcript=transcript,
                    metadata=metadata,
                    official_result=official_result,
                )
                if result is None:
                    raise RuntimeError("record is no longer eligible for non-IDR grading")
                stats["completed"] += 1
                print(
                    f"Regraded {row['evaluation_id']}: "
                    f"{result['outcome']['qa_outcome']} "
                    f"score={result['grading'].get('score') if result['grading'] else None}",
                    flush=True,
                )
            except Exception as exc:
                stats["failed"] += 1
                print(f"Failed {row['evaluation_id']}: {str(exc)[:500]}", flush=True)
    finally:
        conn.close()
    return stats


if __name__ == "__main__":
    print(json.dumps(regrade_non_idr(), indent=2))
