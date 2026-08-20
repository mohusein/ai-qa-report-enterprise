"""Re-evaluate stored, unreviewed transcripts with the current rubric."""
from __future__ import annotations

import argparse
import json

from db import get_connection, init_db, save_evaluation
from engine import QAEngine
from ingestion.call_grouping import combined_group_transcript
from ingestion.worker import evaluate_routed_call, two_agent_not_applicable_result


def regrade_reports(include_reviewed: bool = False, evaluation_id: int | None = None) -> dict[str, int]:
    init_db()
    conn = get_connection()
    review_filter = "" if include_reviewed else "AND review_status IN ('pending', 'needs_review')"
    evaluation_filter = "AND evaluation_id=?" if evaluation_id is not None else ""
    rows = conn.execute(
        f"""
        SELECT *
        FROM CallEvaluations
        WHERE transcription_text IS NOT NULL
          AND transcription_text <> ''
          {review_filter}
          {evaluation_filter}
        ORDER BY evaluation_id
        """, (evaluation_id,) if evaluation_id is not None else ()
    ).fetchall()
    engine = QAEngine()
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
                analysis = (
                    two_agent_not_applicable_result(metadata)
                    if metadata.get("two_agent_conversation") is True
                    else evaluate_routed_call(engine, transcript, metadata)
                )
                save_evaluation(
                    conn, row["call_uuid"], metadata,
                    transcript, analysis,
                )
                # Regrading must not erase an existing supervisor decision.
                conn.execute(
                    """UPDATE CallEvaluations SET review_status=?, reviewed_by=?,
                       reviewed_at=? WHERE call_uuid=?""",
                    (row["review_status"], row["reviewed_by"], row["reviewed_at"],
                     row["call_uuid"]),
                )
                conn.commit()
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Include approved/reviewed calls")
    parser.add_argument("--evaluation-id", type=int, help="Regrade only one saved evaluation")
    args = parser.parse_args()
    print(json.dumps(regrade_reports(
        include_reviewed=args.all, evaluation_id=args.evaluation_id,
    ), indent=2))
