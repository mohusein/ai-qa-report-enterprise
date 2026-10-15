"""Process downloaded SFTP recordings through transcription and QA."""
from __future__ import annotations

import json
import math
import traceback
from pathlib import Path
from typing import Any

from engine import QAEngine
from client_resolution import resolve_client
from config import (
    INGESTION_WORKER_BATCH_SIZE,
    INGESTION_WORKER_MAX_ATTEMPTS,
    INGESTION_WORKER_STALE_MINUTES,
    WHISPER_RETRY_SECONDS,
)
from db import (
    claim_ingestion_batch,
    get_connection,
    init_db,
    recover_stale_processing,
    requeue_ingestion,
    save_evaluation,
    update_ingestion_status,
)
from ingestion.worker import recording_failure_result, RecordingHeartbeat
from transcription import WhisperServiceUnavailable
from ingestion.call_grouping import (
    assign_recording_to_group, claim_ready_groups, combined_group_transcript,
    finish_group, recover_stale_grading, store_segment_transcript,
)
from program_calibration import grade_program_call
from ingestion.graded_backup import backup_pending_recordings


def two_agent_not_applicable_result(metadata: dict) -> dict:
    """Create an auditable no-score result without invoking a grading model."""
    return {
        "program": "UNKNOWN",
        "call_type": "HANGUP_DURING_TRANSFER",
        "overall_status": "NOT_APPLICABLE",
        "pass_rate_credit": None,
        "confidence": 0.99,
        "critical_failures": [],
        "passed_requirements": [],
        "coaching_issues": [],
        "not_applicable_requirements": [],
        "review_flags": [],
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


def evaluate_routed_call(engine: QAEngine, transcript: str, metadata: dict) -> dict:
    """Route every call through the active VA, Debt, or Magnolia profiles."""
    if not metadata.get("agent_name"):
        identity = engine.extract_agent_name(transcript, metadata)
        if identity.get("agent_name"):
            metadata["agent_name"] = identity["agent_name"]
            metadata["agent_name_confidence"] = identity.get("confidence")
            metadata["agent_name_evidence"] = identity.get("evidence")
    return grade_program_call(transcript, metadata)


# Uses concurrency to process multiple recordings instead of one at a time.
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
    recovered_grading = recover_stale_grading(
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
        "requeued": 0,
        "groups_graded": 0,
        "groups_failed": 0,
        "recovered_stale": recovered,
        "recovered_stale_grading": recovered_grading,
        "backups_selected": 0,
        "backed_up": 0,
        "backups_failed": 0,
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

            transcript_stored: bool = store_segment_transcript(
                worker_conn,
                ingestion_id,
                transcript,
                getattr(engine, "last_transcription_result", None),
                processing_token=row["processing_token"],
            )

            if not transcript_stored:
                return recording_failure_result(
                    ingestion_id,
                    "Processing ownership expired; transcript was not saved.",
                )

            group_id, reason = assign_recording_to_group(
                worker_conn,
                row,
                metadata,
            )

            update_ingestion_status(
                worker_conn,
                ingestion_id,
                "grading",
            )

            print(
                f"Grouped recording_id="
                f"{row['record_id'] or ingestion_id} "
                f"into call_group_id={group_id}: {reason}",
                flush=True,
            )

            return {
                "success": True,
                "group_id": group_id,
                "ingestion_id": ingestion_id,
            }

        except WhisperServiceUnavailable as exc:
            print(
                f"Whisper unavailable; recording requeued ingestion_id={ingestion_id}",
                flush=True,
            )
            requeue_ingestion(
                worker_conn,
                ingestion_id,
                "Whisper worker unavailable; retry scheduled",
                WHISPER_RETRY_SECONDS,
            )
            return {
                "success": False,
                "requeued": True,
                "group_id": None,
                "ingestion_id": ingestion_id,
                "error": str(exc),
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
                "failed",
                error=str(exc)[:1000],
            )

            return {
                "success": False,
                "requeued": False,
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

        # max threads are 10 not 3
        max_workers: int = min(10, len(rows))

        if max_workers > 0:
            stale_seconds: float = (
                    float(INGESTION_WORKER_STALE_MINUTES) * 60.0
            )

            if (
                    not math.isfinite(stale_seconds)
                    or stale_seconds <= 0
            ):
                raise ValueError(
                    "INGESTION_WORKER_STALE_MINUTES must be positive"
                )

            heartbeat_interval: float = min(
                30.0,
                stale_seconds / 3.0,
            )
            heartbeat: RecordingHeartbeat = RecordingHeartbeat(
                rows,
                heartbeat_interval,
            )

            heartbeat.start()

            try:
                with ThreadPoolExecutor(
                        max_workers=max_workers,
                        thread_name_prefix="qa-worker",
                ) as executor:
                    futures: list = [
                        executor.submit(process_one_record, row)
                        for row in rows
                    ]

                    for future in as_completed(futures):
                        try:
                            result: dict[str, Any] = future.result()

                            if result["success"]:
                                stats["completed"] += 1
                            elif result.get("requeued"):
                                stats["requeued"] += 1
                            else:
                                stats["failed"] += 1

                        except Exception:
                            traceback.print_exc()
                            stats["failed"] += 1
            finally:
                heartbeat.stop()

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
                    analysis = evaluate_routed_call(engine, transcript, metadata)

                if analysis.get("agent_name"):
                    metadata["agent_name"] = (
                        analysis["agent_name"]
                    )

                # Resolve client from metadata + transcript before persisting.
                if not metadata.get("client"):
                    client_name, client_method = resolve_client(metadata, transcript)
                    metadata["client"] = client_name
                    metadata["client_resolution_method"] = client_method
                    if client_name == "Unmapped Client":
                        analysis.setdefault("review_required", True)
                        analysis["unmapped_client"] = True

                save_evaluation(
                    conn,
                    group_id,
                    metadata,
                    transcript,
                    analysis,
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

        backup_stats = backup_pending_recordings(conn, limit=max(1, limit * 3))
        stats["backups_selected"] = backup_stats["selected"]
        stats["backed_up"] = backup_stats["backed_up"]
        stats["backups_failed"] = backup_stats["failed"]

    finally:
        conn.close()

    return stats
