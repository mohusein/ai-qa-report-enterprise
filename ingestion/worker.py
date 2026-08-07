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
#uses concurrency to upload multiple files, instead of one file at a time
def process_downloaded_batch(
    limit: int = INGESTION_WORKER_BATCH_SIZE,
) -> dict:
    init_db()

    # Main connection is used for claiming the batch and later group grading.
    conn = get_connection()

    recovered = recover_stale_processing(
        conn,
        INGESTION_WORKER_STALE_MINUTES,
    )

    rows = claim_ingestion_batch(
        conn,
        limit,
        INGESTION_WORKER_MAX_ATTEMPTS,
    )

    stats = {
        "selected": len(rows),
        "completed": 0,
        "failed": 0,
        "groups_graded": 0,
        "groups_failed": 0,
        "recovered_stale": recovered,
    }

    def process_one_record(row):
        """
        Process ONE recording in its own thread.

        Each thread gets its own database connection and QAEngine.
        This prevents SQLite/database connections and engine state from
        being shared between threads.
        """
        worker_conn = get_connection()
        engine = QAEngine()

        ingestion_id = row["ingestion_id"]

        try:
            metadata = json.loads(
                row["metadata_json"] or "{}"
            )

            metadata.update({
                "uuid": row["source_call_id"] or row["filename"],
                "filename": row["filename"],
                "total_segments": row["total_segments"],
                "recording_title": row["filename"],
                "agent_username": row["agent_username"],
                "loan_hint": row["loan_type_hint"],
                "lead_phone": row["lead_phone"],
                "call_date": (
                    row["call_started_at"] or ""
                )[:10] or None,
            })

            local_path = Path(row["local_path"] or "")

            if not local_path.is_file():
                raise FileNotFoundError(
                    f"Downloaded recording is missing: {local_path}"
                )

            print(
                f"Starting recording "
                f"recording_id={row['record_id'] or ingestion_id} "
                f"file={row['filename']}",
                flush=True,
            )

            transcript = engine.transcribe_audio(
                str(local_path)
            )

            if not metadata.get("duration"):
                metadata["duration"] = getattr(
                    engine,
                    "last_audio_duration_seconds",
                    None,
                )

            store_segment_transcript(
                worker_conn,
                ingestion_id,
                transcript,
                getattr(
                    engine,
                    "last_transcription_result",
                    None,
                ),
            )

            group_id, reason = assign_recording_to_group(
                worker_conn,
                row,
                metadata,
            )

            print(
                f"Grouped recording_id="
                f"{row['record_id'] or ingestion_id} "
                f"into call_group_id={group_id}: {reason}",
                flush=True,
            )

            update_ingestion_status(
                worker_conn,
                ingestion_id,
                "completed",
            )

            return {
                "success": True,
                "group_id": group_id,
                "ingestion_id": ingestion_id,
            }

        except Exception as exc:
            print(
                f"Recording failed "
                f"ingestion_id={ingestion_id}: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )

            update_ingestion_status(
                worker_conn,
                ingestion_id,
                "process_failed",
                error=str(exc)[:1000],
            )

            return {
                "success": False,
                "group_id": None,
                "ingestion_id": ingestion_id,
                "error": str(exc),
            }

        finally:
            worker_conn.close()

    # this is where the multi-threading happens
    try:
        # ---------------------------------------------------------
        # CONCURRENT TRANSCRIPTION / INGESTION
        # ---------------------------------------------------------
        #
        # Three recordings can now be processed simultaneously.
        #
        from concurrent.futures import (
            ThreadPoolExecutor,
            as_completed,
        )

        max_workers = min(3, len(rows))

        if max_workers > 0:
            with ThreadPoolExecutor(
                max_workers=max_workers,
                thread_name_prefix="qa-worker",
            ) as executor:

                futures = [
                    executor.submit(
                        process_one_record,
                        row,
                    )
                    for row in rows
                ]

                for future in as_completed(futures):
                    result = future.result()

                    if result["success"]:
                        stats["completed"] += 1
                    else:
                        stats["failed"] += 1

        # ---------------------------------------------------------
        # GROUP GRADING
        # ---------------------------------------------------------
        #
        # This stays AFTER the concurrent recording processing.
        # That way all segments have been transcribed/grouped
        # before we attempt to grade a completed call group.
        # ---------------------------------------------------------

        engine = QAEngine()

        for group in claim_ready_groups(conn, limit):
            group_id = group["call_group_id"]

            try:
                transcript, members, metadata = (
                    combined_group_transcript(
                        conn,
                        group_id,
                    )
                )

                print(
                    f"Grading call_group_id={group_id} "
                    f"with recording_ids="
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

                analysis = engine.evaluate_call(
                    transcript,
                    metadata,
                )

                if analysis.get("agent_name"):
                    metadata["agent_name"] = (
                        analysis["agent_name"]
                    )

                save_evaluation(
                    conn,
                    group_id,
                    metadata,
                    transcript,
                    analysis,
                )

                evaluation = conn.execute(
                    """
                    SELECT evaluation_id
                    FROM CallEvaluations
                    WHERE call_group_id=?
                    """,
                    (group_id,),
                ).fetchone()

                if evaluation:
                    try:
                        run_non_idr_shadow(
                            conn,
                            evaluation_id=evaluation[
                                "evaluation_id"
                            ],
                            call_group_id=group_id,
                            transcript=transcript,
                            metadata=metadata,
                            official_result=analysis,
                        )

                    except Exception as shadow_exc:
                        # Shadow processing can never invalidate
                        # an official grade.
                        print(
                            f"Non-IDR shadow failed for "
                            f"call_group_id={group_id}: "
                            f"{type(shadow_exc).__name__}",
                            flush=True,
                        )

                finish_group(
                    conn,
                    group_id,
                )

                stats["groups_graded"] += 1

            except Exception as exc:
                finish_group(
                    conn,
                    group_id,
                    str(exc)[:1000],
                )

                stats["groups_failed"] += 1

    finally:
        conn.close()

    return stats


