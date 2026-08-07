"""Process downloaded SFTP recordings through transcription and QA."""
from __future__ import annotations

import json
from pathlib import Path

from engine import QAEngine
from config import (
    INGESTION_WORKER_BATCH_SIZE,
    INGESTION_WORKER_MAX_ATTEMPTS,
    INGESTION_WORKER_STALE_MINUTES,
)
from db import (
    claim_ingestion_batch,
    get_connection,
    init_db,
    recover_stale_processing,
    save_evaluation,
    update_ingestion_status,
)
from ingestion.call_grouping import (
    assign_recording_to_group, claim_ready_groups, combined_group_transcript,
    finish_group, store_segment_transcript,
)
from non_idr_service import run_non_idr_shadow


def two_agent_not_applicable_result(metadata: dict) -> dict:
    """Create an auditable no-score result without invoking a grading model."""
    return {
        "score": None,
        "loan_type": "TWO_AGENT_CONVERSATION",
        "category": "Not Applicable",
        "summary": "Not applicable: this transferred recording contains two agents speaking.",
        "areas_of_improvement": None,
        "criteria": [],
        "grading_track": "not_applicable_two_agent",
        "calibration_eligible": False,
        "rubric_version": "not-applicable-two-agent-v1",
        "model_name": None,
        "review_required": False,
        "qa_outcome": "NOT_GRADABLE",
        "non_gradable_reason": "TWO_AGENT_CONVERSATION",
    }


def process_downloaded_batch(limit: int = INGESTION_WORKER_BATCH_SIZE) -> dict:
    init_db()
    conn = get_connection()
    recovered = recover_stale_processing(conn, INGESTION_WORKER_STALE_MINUTES)
    rows = claim_ingestion_batch(conn, limit, INGESTION_WORKER_MAX_ATTEMPTS)
    stats = {
        "selected": len(rows), "completed": 0, "failed": 0,
        "groups_graded": 0, "groups_failed": 0, "recovered_stale": recovered,
    }
    engine = QAEngine()
    try:
        for row in rows:
            ingestion_id = row["ingestion_id"]
            try:
                metadata = json.loads(row["metadata_json"] or "{}")
                metadata.update({
                    "uuid": row["source_call_id"] or row["filename"],
                    "filename": row["filename"],
                    "recording_title": row["filename"],
                    "agent_username": row["agent_username"],
                    "loan_hint": row["loan_type_hint"],
                    "lead_phone": row["lead_phone"],
                    "call_date": (row["call_started_at"] or "")[:10] or None,
                })
                local_path = Path(row["local_path"] or "")
                if not local_path.is_file():
                    raise FileNotFoundError(f"Downloaded recording is missing: {local_path}")
                transcript = engine.transcribe_audio(str(local_path))
                if not metadata.get("duration"):
                    metadata["duration"] = getattr(
                        engine, "last_audio_duration_seconds", None
                    )
                store_segment_transcript(
                    conn, ingestion_id, transcript,
                    getattr(engine, "last_transcription_result", None),
                )
                group_id, reason = assign_recording_to_group(conn, row, metadata)
                print(
                    f"Grouped recording_id={row['record_id'] or ingestion_id} "
                    f"into call_group_id={group_id}: {reason}",
                    flush=True,
                )
                update_ingestion_status(conn, ingestion_id, "completed")
                stats["completed"] += 1
            except Exception as exc:
                update_ingestion_status(
                    conn, ingestion_id, "process_failed", error=str(exc)[:1000]
                )
                stats["failed"] += 1
        for group in claim_ready_groups(conn, limit):
            group_id = group["call_group_id"]
            try:
                transcript, members, metadata = combined_group_transcript(conn, group_id)
                print(
                    f"Grading call_group_id={group_id} with recording_ids="
                    f"{metadata['recording_ids']}",
                    flush=True,
                )
                if metadata.get("two_agent_conversation") is True:
                    print(
                        f"Skipping grade for call_group_id={group_id}: "
                        "two-agent transfer conversation is not applicable",
                        flush=True,
                    )
                    analysis = two_agent_not_applicable_result(metadata)
                else:
                    analysis = engine.evaluate_call(transcript, metadata)
                if analysis.get("agent_name"):
                    metadata["agent_name"] = analysis["agent_name"]
                save_evaluation(conn, group_id, metadata, transcript, analysis)
                evaluation = conn.execute(
                    "SELECT evaluation_id FROM CallEvaluations WHERE call_group_id=?",
                    (group_id,),
                ).fetchone()
                if evaluation:
                    try:
                        run_non_idr_shadow(
                            conn, evaluation_id=evaluation["evaluation_id"],
                            call_group_id=group_id, transcript=transcript,
                            metadata=metadata, official_result=analysis,
                        )
                    except Exception as shadow_exc:
                        # Shadow processing can never invalidate an official grade.
                        print(
                            f"Non-IDR shadow failed for call_group_id={group_id}: "
                            f"{type(shadow_exc).__name__}", flush=True,
                        )
                finish_group(conn, group_id)
                stats["groups_graded"] += 1
            except Exception as exc:
                finish_group(conn, group_id, str(exc)[:1000])
                stats["groups_failed"] += 1
    finally:
        conn.close()
    return stats
