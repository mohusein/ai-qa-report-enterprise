"""Process downloaded SFTP recordings through transcription and QA."""
from __future__ import annotations

import json
import traceback
import math
import threading
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from pathlib import Path

from uuid import uuid4
from worker_metrics import worker_metrics

WORKER_ID = f"{os.getpid()}-{uuid4().hex}"

from engine import QAEngine
from client_resolution import resolve_client
from config import (
    INGESTION_WORKER_BATCH_SIZE,
    INGESTION_WORKER_MAX_ATTEMPTS,
    INGESTION_WORKER_STALE_MINUTES,
    WHISPER_RETRY_SECONDS, GRADING_RETRY_SECONDS,
)
from db import (
    claim_ingestion_batch,
    get_connection,
    init_db,
    recover_stale_processing,
    refresh_ingestion_heartbeat,
    requeue_ingestion,
    save_evaluation,
    utc_now,
    update_ingestion_status,
    save_worker_metrics_snapshot,
)


from transcription import TranscriptionRetryableError, WhisperServiceUnavailable
from ingestion.call_grouping import (
    assign_recording_to_group, claim_ready_groups, combined_group_transcript,
    finish_group, recover_stale_grading, store_segment_transcript, requeue_grading,
)
from program_calibration import grade_program_call, grading_failure_result
from calibration_routing import select_calibration, log_resolution
from ingestion.graded_backup import backup_pending_recordings
from audio_validation import prepare_audio_for_transcription, normalize_audio_for_retry


class EmptyTranscriptionError(RuntimeError):
    pass


def resolve_agent_identity(transcript: str, metadata: dict[str, Any], extracted: dict[str, Any] | None = None) -> dict[str, Any]:
    """Separate transcript-supported identity from trusted VICIdial fallback data."""
    extracted = extracted or {}
    spoken: str = str(extracted.get("agent_name") or "").strip()
    evidence: str = str(extracted.get("evidence") or "").strip()
    customer: str = str(metadata.get("customer_name") or "").strip()
    metadata_name: str = str(metadata.get("metadata_agent_name") or "").strip()
    username: str = str(metadata.get("agent_username") or "").strip()
    transcript_folded: str = transcript.casefold()
    evidence_supported: bool = bool(
        spoken and spoken.casefold() in transcript_folded
        and evidence and evidence.casefold() in transcript_folded
        and (not customer or spoken.casefold() != customer.casefold())
    )
    if evidence_supported:
        source: str = (
            "spoken_metadata_match" if metadata_name and spoken.casefold() == metadata_name.casefold()
            else "spoken_self_introduction"
        )
        return {"agent_name": spoken, "spoken_agent_name": spoken,
                "agent_name_source": source,
                "agent_name_confidence": int(extracted.get("confidence") or 0),
                "agent_name_evidence": evidence}
    if metadata_name:
        return {"agent_name": metadata_name, "spoken_agent_name": None,
                "agent_name_source": "vicidial_full_name_fallback",
                "agent_name_confidence": 60, "agent_name_evidence": ""}
    if username:
        return {"agent_name": username.capitalize(), "spoken_agent_name": None,
                "agent_name_source": "username_fallback",
                "agent_name_confidence": 25, "agent_name_evidence": ""}
    return {"agent_name": "Unknown Agent", "spoken_agent_name": None,
            "agent_name_source": "unknown", "agent_name_confidence": 0,
            "agent_name_evidence": ""}


def transcribe_validated_audio(engine: QAEngine, source_path: Path, metadata: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Validate by content and retry one empty transcription with normalized WAV."""
    prepared, probe, prepared_cleanup = prepare_audio_for_transcription(source_path)
    normalized: Path | None = None
    try:
        transcript: str = engine.transcribe_audio(str(prepared), metadata).strip()
        if not transcript:
            normalized: Path | None = normalize_audio_for_retry(source_path)
            transcript: str = engine.transcribe_audio(str(normalized), metadata).strip()
        if not transcript:
            raise EmptyTranscriptionError("Transcription remained empty after one normalized retry")
        return transcript, {
            "audio_format": probe.format_name,
            "audio_duration_seconds": probe.duration_seconds,
            "audio_sample_rate": probe.sample_rate,
            "audio_channels": probe.channels,
            "audio_bit_rate": probe.bit_rate,
            "audio_validation_status": "valid",
            "transcription_status": "completed",
            "transcript_word_count": len(transcript.split()),
        }
    finally:
        if prepared_cleanup:
            prepared_cleanup.unlink(missing_ok=True)
        if normalized:
            normalized.unlink(missing_ok=True)


def two_agent_not_applicable_result(metadata: dict[str, Any]) -> dict[str, Any]:
    """Create an auditable no-score result without invoking a grading model."""
    return {
        "program": "UNKNOWN",
        "call_type": "HANGUP_DURING_TRANSFER",
        "overall_status": "NON_GRADABLE",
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
        "grading_status": "NON_GRADABLE",
        "qa_outcome": "NOT_GRADABLE",
        "non_gradable_reason": "TWO_AGENT_CONVERSATION",
        "is_gradable": False,
        "non_gradable_reason_code": "INSUFFICIENT_CONVERSATION",
        "non_gradable_reason_detail": "The recording contains only an incomplete two-agent handoff.",
    }


def evaluate_routed_call(engine: QAEngine, transcript: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """Select an authoritative calibration, then grade the transcript."""
    route: dict[str, Any] = select_calibration(metadata, transcript)
    metadata.update(route)
    log_resolution(metadata, route)
    if not route.get("selected_calibration"):
        return {
            **route, "program": None, "score": None,
            "overall_status": "REVIEW_REQUIRED", "grading_status": "REVIEW_REQUIRED",
            "review_required": True,
            "review_reason": route.get("calibration_selection_reason"),
            "is_gradable": False, "criteria": [],
            "summary": "Calibration routing could not be resolved from authoritative call metadata.",
        }
    # Agent-name extraction is display enrichment, not a prerequisite for
    # grading an already-routed call. Preserve metadata fallback on its outage.
    identity = {}
    if not str(metadata.get("metadata_agent_name") or "").strip():
        try:
            identity = engine.extract_agent_name(transcript, metadata)
        except Exception as exc:
            metadata["agent_identity_enrichment_error"] = type(exc).__name__
    metadata.update(resolve_agent_identity(transcript, metadata, identity))
    return grade_program_call(
        transcript, metadata, forced_program=route.get("selected_calibration")
    )


def retryable_grading_error(exc: Exception) -> bool:
    import httpx
    from openai import APIConnectionError, APIStatusError
    if isinstance(exc, (TimeoutError, ConnectionError, httpx.TimeoutException,
                        httpx.NetworkError, APIConnectionError)):
        return True
    return isinstance(exc, APIStatusError) and (
        exc.status_code in {408, 429} or exc.status_code >= 500
    )


def recording_failure_result(
    ingestion_id: int,
    error: str,
    requeued: bool = False,
    group_id: str | None = None,
) -> dict[str, Any]:
    return {
        "success": False,
        "requeued": requeued,
        "group_id": group_id,
        "ingestion_id": ingestion_id,
        "error": error,
    }

class RecordingHeartbeat:
    """Refresh batch claims using a separate database connection."""

    def __init__(
        self,
        rows: list[Any],
        interval_seconds: float,
    ) -> None:
        self._claims: list[tuple[int, str]] = [
            (
                row["ingestion_id"],
                str(row["processing_token"] or ""),
            )
            for row in rows
        ]
        self._interval_seconds: float = interval_seconds
        self._stop_event: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None

    def _refresh(self) -> None:
        heartbeat_conn: Any = get_connection()
        active_claims: list[tuple[int, str]] = []

        try:
            for ingestion_id, processing_token in self._claims:
                is_refreshed: bool = refresh_ingestion_heartbeat(
                    heartbeat_conn,
                    ingestion_id,
                    processing_token,
                )

                if is_refreshed:
                    active_claims.append(
                        (ingestion_id, processing_token)
                    )

            self._claims = active_claims
        finally:
            heartbeat_conn.close()

    def _run(self) -> None:
        is_active: bool = bool(self._claims)

        while (
            is_active
            and not self._stop_event.wait(self._interval_seconds)
        ):
            try:
                self._refresh()
            except Exception:
                traceback.print_exc()

            is_active = bool(self._claims)

    def start(self) -> None:
        self._refresh()

        self._thread = threading.Thread(
            target=self._run,
            name="qa-recording-heartbeat",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

        if self._thread is not None:
            self._thread.join()



class GradingOwnershipExpired(RuntimeError):
    """The grading claim no longer belongs to this worker."""


def save_owned_evaluation(
    conn: Any,
    group_id: str,
    metadata: dict[str, Any],
    transcript: str,
    analysis: dict[str, Any],
    grading_token: str,
) -> None:
    """Lock the current claim before calling the existing evaluation writer."""
    try:
        row_lock: str = ""

        if conn.backend == "postgres":
            row_lock = " FOR UPDATE"
        elif not conn.raw.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        owned = conn.execute(
            "SELECT call_group_id FROM CallGroups "
            "WHERE call_group_id=? AND grading_token=? "
            "AND group_status='grading'" + row_lock,
            (group_id, grading_token),
        ).fetchone()
        if not grading_token or owned is None:
            raise GradingOwnershipExpired("Grading ownership expired")
        save_evaluation(conn, group_id, metadata, transcript, analysis)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


class GroupHeartbeat(RecordingHeartbeat):
    """Refresh all claimed groups, including groups waiting to be graded."""

    def __init__(self, rows: list[Any], interval_seconds: float) -> None:
        self._claims: list[tuple[str, str]] = [
            (row["call_group_id"], str(row["grading_token"] or ""))
            for row in rows
        ]
        self._interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread = None

    def _refresh(self) -> None:
        heartbeat_conn: Any = get_connection()
        active_claims: list[tuple[str, str]] = []
        try:
            for group_id, grading_token in self._claims:
                cursor = heartbeat_conn.execute(
                    "UPDATE CallGroups SET updated_at=? "
                    "WHERE call_group_id=? AND grading_token=? "
                    "AND group_status='grading'",
                    (utc_now(), group_id, grading_token),
                )
                is_refreshed: bool = cursor.rowcount == 1
                heartbeat_conn.commit()
                if is_refreshed:
                    active_claims.append((group_id, grading_token))
            self._claims = active_claims
        except Exception:
            heartbeat_conn.rollback()
            raise
        finally:
            heartbeat_conn.close()


# Uses a concurrency to process multiple recordings instead of one at a time.
def process_downloaded_batch(
    limit: int = INGESTION_WORKER_BATCH_SIZE,
    *, stage: str = "all", initialize: bool = True,
) -> dict[str, Any]:
    if stage not in {"all", "transcription", "grading", "backup"}:
        raise ValueError("stage must be all, transcription, grading, or backup")
    stale_seconds: float = float(INGESTION_WORKER_STALE_MINUTES) * 60
    if not math.isfinite(stale_seconds) or stale_seconds <= 0:
        raise ValueError("INGESTION_WORKER_STALE_MINUTES must be positive")
    heartbeat_interval: float = min(30.0, stale_seconds / 3.0)
    if initialize:
        init_db()

    # Main connection is used for claiming the batch and later group grading.
    conn = get_connection()

    try:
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
        ) if stage in {"all", "transcription"} else []

        stats: dict[str, int] = {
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

        def process_one_record(row: Any) -> dict[str, Any]:
            """Process one recording with its own connection and engine."""
            ingestion_id: int = row["ingestion_id"]
            processing_token: str = str(row["processing_token"] or "")

            if not processing_token:
                return recording_failure_result(
                    ingestion_id,
                    "Recording has no processing ownership token.",
                )

            worker_conn = get_connection()

            def save_metadata(metadata: dict[str, Any]) -> bool:
                cursor = worker_conn.execute(
                    """UPDATE IngestedRecordings
                       SET metadata_json=?
                       WHERE ingestion_id=?
                         AND processing_token=?
                         AND status IN ('transcribing', 'processing')""",
                    (
                        json.dumps(metadata),
                        ingestion_id,
                        processing_token,
                    ),
                )

                is_saved: bool = cursor.rowcount == 1

                if is_saved:
                    worker_conn.commit()
                else:
                    worker_conn.rollback()

                return is_saved

            try:
                engine: QAEngine = QAEngine()
                metadata: dict[str, Any] = json.loads(
                    row["metadata_json"] or "{}"
                )

                if not isinstance(metadata, dict):
                    raise ValueError("Recording metadata must be a JSON object")

                row_metadata: dict[str, Any] = {
                    "uuid": row["source_call_id"] or row["filename"],
                    "filename": row["filename"],
                    "total_segments": row["total_segments"],
                    "recording_title": row["filename"],
                    "agent_username": row["agent_username"],
                    "loan_hint": row["loan_type_hint"],
                    "lead_phone": row["lead_phone"],
                    "call_date": (row["call_started_at"] or "")[:10] or None,
                }

                for key, value in row_metadata.items():
                    if value is not None and value != "":
                        metadata[key] = value

                local_path: Path = Path(row["local_path"] or "")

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

                try:
                    with worker_metrics.track("transcription"):
                        transcript, validation = transcribe_validated_audio(
                            engine,
                            local_path,
                            metadata,
                        )
                    metadata.update(validation)

                except (WhisperServiceUnavailable, TranscriptionRetryableError):
                    raise

                except Exception as exc:
                    worker_conn.rollback()

                    metadata.update({
                        "audio_validation_status": "error",
                        "transcription_status": "error",
                        "transcript_word_count": 0,
                        "processing_error": (
                            f"{type(exc).__name__}: {exc}"
                        )[:1000],
                    })

                    if not save_metadata(metadata):
                        return recording_failure_result(
                            ingestion_id,
                            "Processing ownership expired; metadata was not saved.",
                        )

                    raise

                if not metadata.get("duration"):
                    duration: object = metadata.get("audio_duration_seconds")

                    if duration is None:
                        duration = getattr(
                            engine,
                            "last_audio_duration_seconds",
                            None,
                        )

                    metadata["duration"] = duration

                if not save_metadata(metadata):
                    return recording_failure_result(
                        ingestion_id,
                        "Processing ownership expired; metadata was not saved.",
                    )

                is_transcript_stored: bool = store_segment_transcript(
                    worker_conn,
                    ingestion_id,
                    transcript,
                    getattr(engine, "last_transcription_result", None),
                    processing_token=processing_token,
                )

                if not is_transcript_stored:
                    return recording_failure_result(
                        ingestion_id,
                        "Processing ownership expired; transcript was not saved.",
                    )

                group_id, reason = assign_recording_to_group(
                    worker_conn,
                    row,
                    metadata,
                    processing_token=processing_token,
                )

                is_status_updated: bool = update_ingestion_status(
                    worker_conn,
                    ingestion_id,
                    "grading",
                    processing_token=processing_token,
                )

                if not is_status_updated:
                    return recording_failure_result(
                        ingestion_id,
                        "Processing ownership expired; status was not updated.",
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

            except (WhisperServiceUnavailable, TranscriptionRetryableError) as exc:
                worker_conn.rollback()

                is_requeued: bool = requeue_ingestion(
                    worker_conn,
                    ingestion_id,
                    f"{type(exc).__name__}: {exc}"[:1000],
                    WHISPER_RETRY_SECONDS,
                    processing_token=processing_token,
                )

                if is_requeued:
                    return recording_failure_result(
                        ingestion_id,
                        str(exc),
                        requeued=True,
                    )
                else:
                    return recording_failure_result(
                        ingestion_id,
                        "Processing ownership expired; recording was not requeued.",
                    )

            except Exception as exc:
                traceback.print_exc()
                worker_conn.rollback()

                is_status_updated: bool = update_ingestion_status(
                    worker_conn,
                    ingestion_id,
                    "failed",
                    error=f"{type(exc).__name__}: {exc}"[:1000],
                    processing_token=processing_token,
                )

                if is_status_updated:
                    return recording_failure_result(
                        ingestion_id,
                        str(exc),
                    )
                else:
                    return recording_failure_result(
                        ingestion_id,
                        "Processing ownership expired; failure status was not saved.",
                    )

            finally:
                worker_conn.close()
        # ---------------------------------------------------------
        # CONCURRENT TRANSCRIPTION / INGESTION
        # ---------------------------------------------------------
        #
        # Process up to ten recordings concurrently.
        #
        max_workers: int = min(10, len(rows))

        if max_workers > 0:
            recording_heartbeat = RecordingHeartbeat(rows, heartbeat_interval)
            try:
                recording_heartbeat.start()
                with ThreadPoolExecutor(
                    max_workers=max_workers,
                    thread_name_prefix="qa-worker",
                ) as executor:

                    futures: list = [
                        executor.submit(
                            process_one_record,
                            row,
                        )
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
                recording_heartbeat.stop()

        # ---------------------------------------------------------
        # GROUP GRADING
        # ---------------------------------------------------------
        #
        # This stays AFTER the concurrent recording processing.
        # That way all segments have been transcribed/grouped
        # before we attempt to grade a completed call group.
        # ---------------------------------------------------------

        def grade_one_group(group: Any) -> dict[str, int]:
            """Grade one claimed group with its own connection and engine."""
            group_conn: Any = get_connection()
            group_counts: dict[str, int] = {
                "groups_graded": 0,
                "groups_failed": 0,
                "requeued": 0,
            }

            try:
                engine: QAEngine = QAEngine()
                group_id: str = group["call_group_id"]
                transcript: str = ""
                members: list[Any] = []
                metadata: dict[str, Any] = {
                    "call_group_id": group_id,
                }

                try:
                    transcript, members, metadata = combined_group_transcript(
                        group_conn,
                        group_id,
                    )
                    group_conn.commit()

                    is_transcript_missing: bool = bool(
                        metadata.get("transcript_segment_text_missing")
                        or not transcript.strip()
                    )

                    if is_transcript_missing:
                        if not members:
                            raise RuntimeError(
                                "Call group contains no recording members"
                            )

                        row_lock: str = ""
                        if group_conn.backend == "postgres":
                            row_lock = " FOR UPDATE"
                        elif not group_conn.raw.in_transaction:
                            group_conn.execute("BEGIN IMMEDIATE")
                        owned = group_conn.execute(
                            "SELECT call_group_id FROM CallGroups "
                            "WHERE call_group_id=? AND grading_token=? "
                            "AND group_status='grading'" + row_lock,
                            (group_id, group["grading_token"]),
                        ).fetchone()
                        if owned is None:
                            raise GradingOwnershipExpired("Grading ownership expired")

                        reason: str = "TRANSCRIPT_SEGMENT_TEXT_MISSING"
                        requeued_count: int = 0

                        for member in members:
                            cursor: Any = group_conn.execute(
                                """UPDATE IngestedRecordings
                                   SET status='queued',
                                       transcription_status=NULL,
                                       transcription_segments_json=NULL,
                                       last_error=?,
                                       next_attempt_at=?,
                                       updated_at=?
                                   WHERE ingestion_id=?
                                     AND call_group_id=?
                                     AND processing_token IS NULL
                                     AND status='grading'
                                     AND TRIM(
                                         COALESCE(transcription_text, '')
                                     )=''""",
                                (
                                    reason,
                                    utc_now(),
                                    utc_now(),
                                    member["ingestion_id"],
                                    group_id,
                                ),
                            )
                            requeued_count += cursor.rowcount

                        if requeued_count == 0:
                            raise RuntimeError(
                                "No unowned missing transcript could be requeued"
                            )

                        group_conn.execute(
                            """UPDATE CallGroups
                               SET group_status='accumulating',
                                   grading_token=NULL,
                                   last_error=?,
                                   ready_after=?,
                                   updated_at=?
                               WHERE call_group_id=?
                                 AND group_status='grading'""",
                            (
                                reason,
                                utc_now(),
                                utc_now(),
                                group_id,
                            ),
                        )
                        group_conn.commit()
                        group_counts["requeued"] += requeued_count

                    else:
                        print(
                            f"Grading call_group_id={group_id} "
                            f"with recording_ids="
                            f"{metadata.get('recording_ids', [])}",
                            flush=True,
                        )

                        with worker_metrics.track("grading"):
                            analysis: dict[str, Any] = evaluate_routed_call(
                                engine,
                                transcript,
                                metadata,
                            )

                        is_script_pending: bool = (
                                analysis.get("script_resolution_status")
                                == "pending_script_resolution"
                        )

                        if is_script_pending:
                            row_lock: str = ""
                            if group_conn.backend == "postgres":
                                row_lock = " FOR UPDATE"
                            elif not group_conn.raw.in_transaction:
                                group_conn.execute("BEGIN IMMEDIATE")
                            owned = group_conn.execute(
                                "SELECT call_group_id FROM CallGroups "
                                "WHERE call_group_id=? AND grading_token=? "
                                "AND group_status='grading'" + row_lock,
                                (group_id, group["grading_token"]),
                            ).fetchone()
                            if owned is None:
                                raise GradingOwnershipExpired("Grading ownership expired")

                            for member in members:
                                member_metadata: dict[str, Any]

                                try:
                                    member_metadata = json.loads(
                                        member["metadata_json"] or "{}"
                                    )
                                except (TypeError, json.JSONDecodeError):
                                    member_metadata = {}

                                if not isinstance(member_metadata, dict):
                                    member_metadata = {}

                                member_metadata.update({
                                    "script_resolution_status":
                                        "pending_script_resolution",
                                    "script_resolution_reason":
                                        analysis.get(
                                            "calibration_selection_reason"
                                        ),
                                })

                                group_conn.execute(
                                    """UPDATE IngestedRecordings
                                       SET metadata_json=?, updated_at=?
                                       WHERE ingestion_id=?
                                         AND call_group_id=?
                                         AND processing_token IS NULL
                                         AND status='grading'""",
                                    (
                                        json.dumps(member_metadata),
                                        utc_now(),
                                        member["ingestion_id"],
                                        group_id,
                                    ),
                                )

                            group_conn.execute(
                                """UPDATE CallGroups
                                   SET group_status='pending_script_resolution',
                                       grading_token=NULL,
                                       last_error=?, updated_at=?
                                   WHERE call_group_id=?
                                     AND group_status='grading'""",
                                (
                                    analysis.get(
                                        "calibration_selection_reason"
                                    ),
                                    utc_now(),
                                    group_id,
                                ),
                            )
                            group_conn.commit()
                            group_counts["requeued"] += 1

                        else:
                            if analysis.get("agent_name"):
                                metadata["agent_name"] = analysis["agent_name"]

                            if not metadata.get("client"):
                                if analysis.get("selected_calibration"):
                                    metadata["selected_calibration"] = (
                                        analysis["selected_calibration"]
                                    )

                                client_name: str
                                client_method: str
                                client_name, client_method = resolve_client(
                                    metadata,
                                    transcript,
                                )

                                metadata["client"] = client_name
                                metadata["client_resolution_method"] = (
                                    client_method
                                )

                                if client_name == "Unmapped Client":
                                    analysis["review_required"] = True
                                    analysis["unmapped_client"] = True

                            save_owned_evaluation(
                                group_conn, group_id, metadata, transcript, analysis,
                                group["grading_token"],
                            )
                            is_group_finished: bool = finish_group(
                                group_conn, group_id,
                                grading_token=group["grading_token"],
                            )
                            if is_group_finished:
                                group_counts["groups_graded"] += 1
                            else:
                                group_counts["groups_failed"] += 1

                except GradingOwnershipExpired:
                    group_conn.rollback()
                    group_counts["groups_failed"] += 1

                except Exception as exc:
                    group_conn.rollback()

                    if retryable_grading_error(exc):
                        if requeue_grading(group_conn, group_id, group["grading_token"], GRADING_RETRY_SECONDS):
                            group_counts["requeued"] += 1
                            print(json.dumps({"event":"grading_requeued", "error_type":type(exc).__name__}), flush=True)
                        else:
                            group_counts["groups_failed"] += 1
                        return group_counts

                    traceback.print_exc()
                    try:
                        error_result: dict[str, Any] = grading_failure_result(
                            transcript,
                            metadata,
                            exc,
                        )

                        save_owned_evaluation(
                            group_conn, group_id, metadata, transcript, error_result,
                            group["grading_token"],
                        )

                        print(
                            json.dumps({
                                "event": "grading_failed",
                                "call_group_id": group_id,
                                "grading_status": "REVIEW_REQUIRED",
                                "error_type": type(exc).__name__,
                            }),
                            flush=True,
                        )

                        finish_group(
                            group_conn,
                            group_id,
                            error=f"{type(exc).__name__}: {exc}"[:1000],
                            grading_token=group["grading_token"],
                        )
                    except Exception:
                        group_conn.rollback()
                        traceback.print_exc()

                    group_counts["groups_failed"] += 1
                return group_counts
            finally:
                try:
                    group_conn.rollback()
                finally:
                    group_conn.close()

        groups: list[Any] = claim_ready_groups(conn, limit) if stage in {"all", "grading"} else []
        grading_workers: int = min(10, len(groups))

        if grading_workers > 0:
            group_heartbeat = GroupHeartbeat(groups, heartbeat_interval)
            try:
                group_heartbeat.start()
                with ThreadPoolExecutor(
                    max_workers=grading_workers,
                    thread_name_prefix="qa-grade",
                ) as grading_executor:
                    grading_futures = [
                        grading_executor.submit(grade_one_group, group)
                        for group in groups
                    ]

                    for future in as_completed(grading_futures):
                        try:
                            group_counts = future.result()
                            for key, count in group_counts.items():
                                stats[key] += count
                        except Exception:
                            traceback.print_exc()
                            stats["groups_failed"] += 1
            finally:
                group_heartbeat.stop()

        # Drain completed recordings using the backup function's public limit.
        backup_stats: dict[str, int] = (
            backup_pending_recordings(conn, limit=max(1, limit * 10))
            if stage in {"all", "backup"} else {"selected": 0, "backed_up": 0, "failed": 0}
        )

        stats["backups_selected"] = backup_stats["selected"]
        stats["backed_up"] = backup_stats["backed_up"]
        stats["backups_failed"] = backup_stats["failed"]

        return stats

    finally:
        try:
            save_worker_metrics_snapshot(
                worker_id=WORKER_ID,
                snapshot={
                    "operations": worker_metrics.snapshot(),
                    "uptime_seconds": worker_metrics.uptime_seconds(),
                    "throughput_per_hour": {
                        "transcription": worker_metrics.throughput_per_hour(
                            "transcription"
                        ),
                        "grading": worker_metrics.throughput_per_hour(
                            "grading"
                        ),
                    },
                },
            )
        except Exception:
            traceback.print_exc()
        finally:
            conn.close()
