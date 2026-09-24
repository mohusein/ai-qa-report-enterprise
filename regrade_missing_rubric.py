"""Regrade stored transcripts whose prior model response lacked rubric data."""
from db import get_connection, init_db, save_evaluation
from engine import QAEngine


if __name__ == "__main__":
    init_db()
    conn = get_connection()
    rows = conn.execute(
        """SELECT * FROM CallEvaluations
           WHERE transcription_text IS NOT NULL AND transcription_text <> ''
             AND rubric_version IS NULL
           ORDER BY evaluation_id"""
    ).fetchall()
    engine = QAEngine()
    completed = failed = 0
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
            analysis = engine.evaluate_call(row["transcription_text"], metadata)
            if not analysis.get("rubric_version"):
                failed += 1
                print(f"Still incomplete {row['evaluation_id']}", flush=True)
                continue
            save_evaluation(
                conn, row["call_uuid"], metadata,
                row["transcription_text"], analysis,
            )
            completed += 1
            print(
                f"Regraded {row['evaluation_id']}: {analysis['score']}/100",
                flush=True,
            )
    finally:
        conn.close()
    print({"selected": len(rows), "completed": completed, "failed": failed})
