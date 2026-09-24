"""Recalculate saved evaluations with the equal-weight calibration."""
import json

from db import get_connection, init_db
from rubric import RUBRIC_VERSION, score_criteria


def rescore_saved_evaluations() -> tuple[int, int]:
    init_db()
    conn = get_connection()
    updated = skipped = 0
    try:
        rows = conn.execute(
            """SELECT evaluation_id, transcription_text, grading_json
               FROM CallEvaluations"""
        ).fetchall()
        for row in rows:
            try:
                analysis = json.loads(row["grading_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                skipped += 1
                continue
            criteria = analysis.get("criteria")
            if not isinstance(criteria, list):
                skipped += 1
                continue
            scoring = score_criteria(criteria, row["transcription_text"] or "")
            analysis.update(scoring)
            conn.execute(
                """UPDATE CallEvaluations
                   SET qa_score=?, grading_json=?, rubric_version=?
                   WHERE evaluation_id=?""",
                (
                    scoring["score"],
                    json.dumps(analysis),
                    RUBRIC_VERSION,
                    row["evaluation_id"],
                ),
            )
            updated += 1
        conn.commit()
        return updated, skipped
    finally:
        conn.close()


if __name__ == "__main__":
    updated, skipped = rescore_saved_evaluations()
    print(f"Updated: {updated}")
    print(f"Skipped: {skipped}")
