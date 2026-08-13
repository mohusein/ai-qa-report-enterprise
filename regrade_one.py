"""Regrade one stored evaluation and refresh its non-IDR shadow result."""
from __future__ import annotations

import argparse
import json

from db import get_connection, init_db, save_evaluation
from engine import QAEngine
from ingestion.worker import evaluate_routed_call
from non_idr_service import run_non_idr_shadow


def regrade_one(evaluation_id: int) -> dict:
    init_db()
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM CallEvaluations WHERE evaluation_id=?", (evaluation_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Evaluation {evaluation_id} was not found.")
        transcript = row["transcription_text"] or ""
        if not transcript.strip():
            raise ValueError(f"Evaluation {evaluation_id} has no transcript.")
        metadata = {
            "call_group_id": row["call_group_id"],
            "agent_name": row["agent_name"],
            "agent_id": row["agent_id"],
            "duration": row["duration_seconds"],
            "hangup": row["hangup_source"],
            "transfer_ext": row["transfer_destination"],
            "lead_phone": row["lead_phone"],
            "call_date": row["call_date"],
            "loan_hint": row["detected_loan_type"],
            "database_program": row["calibration_program"],
        }
        # Release the read transaction before the comparatively slow model
        # request so worker schema checks cannot deadlock with the later upsert.
        conn.commit()
        analysis = evaluate_routed_call(QAEngine(), transcript, metadata)
        save_evaluation(conn, row["call_uuid"], metadata, transcript, analysis)
        refreshed = conn.execute(
            "SELECT evaluation_id FROM CallEvaluations WHERE call_uuid=?",
            (row["call_uuid"],),
        ).fetchone()[0]
        shadow = run_non_idr_shadow(
            conn, evaluation_id=refreshed,
            call_group_id=row["call_group_id"] or row["call_uuid"],
            transcript=transcript, metadata=metadata, official_result=analysis,
        )
        return {
            "evaluation_id": refreshed,
            "score": analysis.get("score"),
            "loan_type": analysis.get("loan_type"),
            "rubric_version": analysis.get("rubric_version"),
            "non_idr_outcome": (shadow or {}).get("outcome"),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("evaluation_id", type=int)
    args = parser.parse_args()
    print(json.dumps(regrade_one(args.evaluation_id), indent=2))
