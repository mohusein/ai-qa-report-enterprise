"""Process downloaded SFTP recordings through transcription and QA."""
from __future__ import annotations

import json
from pathlib import Path

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    RateLimitError,
)

from audio_validation import (
    normalize_audio_for_retry,
    prepare_audio_for_transcription,
)
from calibration_routing import (
    log_resolution,
    select_calibration,
)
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
    utc_now,
)
from engine import QAEngine
from ingestion.call_grouping import (
    assign_recording_to_group,
    claim_ready_groups,
    combined_group_transcript,
    finish_group,
    recover_stale_grading,
    requeue_group,
    store_segment_transcript,
)
from ingestion.graded_backup import backup_pending_recordings
from program_calibration import (
    grade_program_call,
    grading_failure_result,
)
from transcription import (
    TranscriptionRetryableError,
    WhisperServiceUnavailable,
)


class EmptyTranscriptionError(RuntimeError):
    pass


def resolve_agent_identity(
    transcript: str,
    metadata: dict,
    extracted: dict | None = None,
) -> dict:
    """Separate transcript-supported identity from trusted VICIdial fallback data."""
    extracted = extracted or {}

    spoken = str(
        extracted.get("agent_name") or ""
    ).strip()

    evidence = str(
        extracted.get("evidence") or ""
    ).strip()

    customer = str(
        metadata.get("customer_name") or ""
    ).strip()

    metadata_name = str(
        metadata.get("metadata_agent_name") or ""
    ).strip()

    username = str(
        metadata.get("agent_username") or ""
    ).strip()

    transcript_folded = transcript.casefold()

    evidence_supported = bool(
        spoken
        and spoken.casefold() in transcript_folded
        and evidence
        and evidence.casefold() in transcript_folded
        and (
            not customer
            or spoken.casefold() != customer.casefold()
        )
    )

    if evidence_supported:
        if (
            metadata_name
            and spoken.casefold()
            == metadata_name.casefold()
        ):
            source = "spoken_metadata_match"
        else:
            source = "spoken_self_introduction"

        return {
            "agent_name": spoken,
            "spoken_agent_name": spoken,
            "agent_name_source": source,
            "agent_name_confidence": int(
                extracted.get("confidence") or 0
            ),
            "agent_name_evidence": evidence,
        }

    if metadata_name:
        return {
            "agent_name": metadata_name,
            "spoken_agent_name": None,
            "agent_name_source":
                "vicidial_full_name_fallback",
            "agent_name_confidence": 60,
            "agent_name_evidence": "",
        }

    if username:
        return {
            "agent_name": username.capitalize(),
            "spoken_agent_name": None,
            "agent_name_source": "username_fallback",
            "agent_name_confidence": 25,
            "agent_name_evidence": "",
        }

    return {
        "agent_name": "Unknown Agent",
        "spoken_agent_name": None,
        "agent_name_source": "unknown",
        "agent_name_confidence": 0,
        "agent_name_evidence": "",
    }


def transcribe_validated_audio(
    engine: QAEngine,
    source_path: Path,
    metadata: dict | None = None,
) -> tuple[str, dict]:
    """
    Validate audio by content and retry one empty
    transcription with normalized WAV.
    """
    prepared, probe, prepared_cleanup = (
        prepare_audio_for_transcription(
            source_path
        )
    )

    normalized = None

    try:
        transcript = engine.transcribe_audio(
            str(prepared),
            metadata,
        ).strip()

        if not transcript:
            normalized = normalize_audio_for_retry(
                source_path
            )

            transcript = engine.transcribe_audio(
                str(normalized),
                metadata,
            ).strip()

        if not transcript:
            raise EmptyTranscriptionError(
                "Transcription remained empty "
                "after one normalized retry"
            )

        return transcript, {
            "audio_format": probe.format_name,
            "audio_duration_seconds":
                probe.duration_seconds,
            "audio_sample_rate": probe.sample_rate,
            "audio_channels": probe.channels,
            "audio_bit_rate": probe.bit_rate,
            "audio_validation_status": "valid",
            "transcription_status": "completed",
            "transcript_word_count":
                len(transcript.split()),
        }

    finally:
        if prepared_cleanup:
            prepared_cleanup.unlink(
                missing_ok=True
            )

        if normalized:
            normalized.unlink(
                missing_ok=True
            )


def two_agent_not_applicable_result(
    metadata: dict,
) -> dict:
    """
    Create an auditable no-score result without
    invoking a grading model.
    """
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
        "summary":
            "Not applicable: this transferred "
            "recording contains two agents speaking.",
        "areas_of_improvement": None,
        "criteria": [],
        "grading_track":
            "not_applicable_two_agent",
        "calibration_eligible": False,
        "rubric_version":
            "not-applicable-two-agent-v1",
        "model_name": None,
        "review_required": False,
        "grading_status": "NON_GRADABLE",
        "qa_outcome": "NOT_GRADABLE",
        "non_gradable_reason":
            "TWO_AGENT_CONVERSATION",
        "is_gradable": False,
        "non_gradable_reason_code":
            "INSUFFICIENT_CONVERSATION",
        "non_gradable_reason_detail":
            "The recording contains only an "
            "incomplete two-agent handoff.",
    }


def evaluate_routed_call(
    engine: QAEngine,
    transcript: str,
    metadata: dict,
) -> dict:
    """
    Route every call through the active
    VA, Debt, or Magnolia profiles.
    """
    identity = engine.extract_agent_name(
        transcript,
        metadata,
    )

    metadata.update(
        resolve_agent_identity(
            transcript,
            metadata,
            identity,
        )
    )

    route = select_calibration(
        metadata,
        transcript,
    )

    metadata.update(route)

    log_resolution(
        metadata,
        route,
    )

    if not route.get("selected_calibration"):
        return {
            **route,
            "program": None,
            "score": None,
            "overall_status": "REVIEW_REQUIRED",
            "grading_status": "REVIEW_REQUIRED",
            "review_required": True,
            "review_reason": route.get(
                "calibration_selection_reason"
            ),
            "is_gradable": False,
            "criteria": [],
            "summary":
                "Calibration routing could not "
                "be resolved from authoritative "
                "call metadata.",
        }

    return grade_program_call(
        transcript,
        metadata,
        forced_program=route.get(
            "selected_calibration"
        ),
    )


# Uses concurrency to process multiple recordings
# instead of one at a time.
def process_downloaded_batch(
    limit: int = INGESTION_WORKER_BATCH_SIZE,
) -> dict:
    init_db()

    # Main connection is used for claiming the batch
    # and later group grading.
    conn = get_connection()

    try:
        recovered = recover_stale_processing(
            conn,
            INGESTION_WORKER_STALE_MINUTES,
        )

        recovered_grading = (
            recover_stale_grading(
                conn,
                INGESTION_WORKER_STALE_MINUTES,
            )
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
            "groups_requeued": 0,
            "groups_graded": 0,
            "groups_failed": 0,
            "recovered_stale": recovered,
            "recovered_stale_grading":
                recovered_grading,
            "backups_selected": 0,
            "backed_up": 0,
            "backups_failed": 0,
        }

        def process_one_record(row):
            """
            Process one recording in its own thread.

            Each thread receives its own database
            connection and QAEngine.
            """
            worker_conn = get_connection()
            engine = QAEngine()

            ingestion_id = row[
                "ingestion_id"
            ]

            try:
                metadata = json.loads(
                    row["metadata_json"] or "{}"
                )

                metadata.update({
                    "uuid":
                        row["source_call_id"]
                        or row["filename"],
                    "filename":
                        row["filename"],
                    "total_segments":
                        row["total_segments"],
                    "recording_title":
                        row["filename"],
                    "agent_username":
                        row["agent_username"],
                    "loan_hint":
                        row["loan_type_hint"],
                    "lead_phone":
                        row["lead_phone"],
                    "call_date": (
                        row["call_started_at"]
                        or ""
                    )[:10] or None,
                })

                local_path = Path(
                    row["local_path"] or ""
                )

                if not local_path.is_file():
                    raise FileNotFoundError(
                        "Downloaded recording "
                        f"is missing: {local_path}"
                    )

                print(
                    "Starting recording "
                    "recording_id="
                    f"{row['record_id'] or ingestion_id} "
                    f"file={row['filename']}",
                    flush=True,
                )

                try:
                    transcript, validation = (
                        transcribe_validated_audio(
                            engine,
                            local_path,
                            metadata,
                        )
                    )

                    metadata.update(
                        validation
                    )

                except (
                    WhisperServiceUnavailable,
                    TranscriptionRetryableError,
                ):
                    raise

                except Exception as exc:
                    metadata.update({
                        "audio_validation_status":
                            "error",
                        "transcription_status":
                            "permanent_failed",
                        "transcript_word_count": 0,
                        "processing_error":
                            f"{type(exc).__name__}: "
                            "transcription processing "
                            "failed",
                    })

                    worker_conn.execute(
                        """
                        UPDATE IngestedRecordings
                        SET metadata_json=?,
                            transcription_status=
                                'permanent_failed'
                        WHERE ingestion_id=?
                        """,
                        (
                            json.dumps(metadata),
                            ingestion_id,
                        ),
                    )

                    worker_conn.commit()

                    group_id, _ = (
                        assign_recording_to_group(
                            worker_conn,
                            row,
                            metadata,
                        )
                    )

                    metadata[
                        "call_group_id"
                    ] = group_id

                    analysis = (
                        grading_failure_result(
                            "",
                            metadata,
                            exc,
                        )
                    )

                    analysis.update({
                        "is_gradable": True,
                        "processing_error":
                            metadata[
                                "processing_error"
                            ],
                        "review_reason":
                            "Transcription failed "
                            "for audio that could "
                            "not be graded.",
                    })

                    save_evaluation(
                        worker_conn,
                        group_id,
                        metadata,
                        "",
                        analysis,
                    )

                    update_ingestion_status(
                        worker_conn,
                        ingestion_id,
                        "failed",
                        error=metadata[
                            "processing_error"
                        ],
                    )

                    finish_group(
                        worker_conn,
                        group_id,
                    )

                    return {
                        "success": False,
                        "requeued": False,
                        "group_id": group_id,
                        "ingestion_id":
                            ingestion_id,
                        "error": metadata[
                            "processing_error"
                        ],
                    }

                worker_conn.execute(
                    """
                    UPDATE IngestedRecordings
                    SET metadata_json=?
                    WHERE ingestion_id=?
                    """,
                    (
                        json.dumps(metadata),
                        ingestion_id,
                    ),
                )

                worker_conn.commit()

                if not metadata.get("duration"):
                    metadata["duration"] = (
                        getattr(
                            engine,
                            "last_audio_duration_seconds",
                            None,
                        )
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

                group_id, reason = (
                    assign_recording_to_group(
                        worker_conn,
                        row,
                        metadata,
                    )
                )

                update_ingestion_status(
                    worker_conn,
                    ingestion_id,
                    "grading",
                )

                print(
                    "Grouped recording_id="
                    f"{row['record_id'] or ingestion_id} "
                    "into call_group_id="
                    f"{group_id}: {reason}",
                    flush=True,
                )

                return {
                    "success": True,
                    "group_id": group_id,
                    "ingestion_id":
                        ingestion_id,
                }

            except (
                WhisperServiceUnavailable,
                TranscriptionRetryableError,
            ) as exc:
                print(
                    "Transcription provider "
                    "unavailable; recording "
                    "requeued ingestion_id="
                    f"{ingestion_id}",
                    flush=True,
                )

                requeue_ingestion(
                    worker_conn,
                    ingestion_id,
                    "Transcription provider "
                    "temporarily unavailable; "
                    "retry scheduled",
                    WHISPER_RETRY_SECONDS,
                )

                return {
                    "success": False,
                    "requeued": True,
                    "group_id": None,
                    "ingestion_id":
                        ingestion_id,
                    "error": str(exc),
                }

            except Exception as exc:
                print(
                    "Recording failed "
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
                    "ingestion_id":
                        ingestion_id,
                    "error": str(exc),
                }

            finally:
                worker_conn.close()

        # -------------------------------------------------
        # CONCURRENT TRANSCRIPTION / INGESTION
        # -------------------------------------------------

        from concurrent.futures import (
            ThreadPoolExecutor,
            as_completed,
        )

        max_workers = min(
            3,
            len(rows),
        )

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

                for future in as_completed(
                    futures
                ):
                    result = future.result()

                    if result["success"]:
                        stats[
                            "completed"
                        ] += 1

                    elif result.get(
                        "requeued"
                    ):
                        stats[
                            "requeued"
                        ] += 1

                    else:
                        stats[
                            "failed"
                        ] += 1

        # -------------------------------------------------
        # GROUP GRADING
        # -------------------------------------------------

        engine = QAEngine()

        for group in claim_ready_groups(
            conn,
            limit,
        ):
            group_id = group[
                "call_group_id"
            ]

            transcript = ""
            metadata = {}

            try:
                transcript, members, metadata = (
                    combined_group_transcript(
                        conn,
                        group_id,
                    )
                )

                print(
                    "Grading call_group_id="
                    f"{group_id} "
                    "with recording_ids="
                    f"{metadata['recording_ids']}",
                    flush=True,
                )

                # -----------------------------------------
                # MISSING TRANSCRIPT SEGMENT
                # -----------------------------------------

                if metadata.get(
                    "transcript_segment_text_missing"
                ):
                    for member in members:
                        conn.execute(
                            """
                            UPDATE IngestedRecordings
                            SET status='queued',
                                transcription_status=NULL,
                                last_error=?,
                                updated_at=?
                            WHERE ingestion_id=?
                            """,
                            (
                                "TRANSCRIPT_SEGMENT_"
                                "TEXT_MISSING",
                                utc_now(),
                                member[
                                    "ingestion_id"
                                ],
                            ),
                        )

                    conn.execute(
                        """
                        UPDATE CallGroups
                        SET group_status='accumulating',
                            last_error=?,
                            ready_after=?,
                            updated_at=?
                        WHERE call_group_id=?
                        """,
                        (
                            "TRANSCRIPT_SEGMENT_"
                            "TEXT_MISSING",
                            utc_now(),
                            utc_now(),
                            group_id,
                        ),
                    )

                    conn.commit()

                    stats[
                        "requeued"
                    ] += 1

                else:
                    # -------------------------------------
                    # GRADE CALL
                    # -------------------------------------

                    if (
                        metadata.get(
                            "two_agent_conversation"
                        )
                        is True
                    ):
                        print(
                            "Skipping grade for "
                            "call_group_id="
                            f"{group_id}: "
                            "two-agent transfer "
                            "conversation is not "
                            "applicable",
                            flush=True,
                        )

                        analysis = (
                            two_agent_not_applicable_result(
                                metadata
                            )
                        )

                    else:
                        analysis = (
                            evaluate_routed_call(
                                engine,
                                transcript,
                                metadata,
                            )
                        )

                    # -------------------------------------
                    # SCRIPT RESOLUTION
                    # -------------------------------------

                    if (
                        analysis.get(
                            "script_resolution_status"
                        )
                        == "pending_script_resolution"
                    ):
                        for member in members:
                            try:
                                member_metadata = (
                                    json.loads(
                                        member[
                                            "metadata_json"
                                        ]
                                        or "{}"
                                    )
                                )

                            except (
                                TypeError,
                                json.JSONDecodeError,
                            ):
                                member_metadata = {}

                            member_metadata.update({
                                "script_resolution_status":
                                    "pending_script_resolution",
                                "script_resolution_reason":
                                    analysis.get(
                                        "calibration_selection_reason"
                                    ),
                            })

                            conn.execute(
                                """
                                UPDATE IngestedRecordings
                                SET metadata_json=?,
                                    updated_at=?
                                WHERE ingestion_id=?
                                """,
                                (
                                    json.dumps(
                                        member_metadata
                                    ),
                                    utc_now(),
                                    member[
                                        "ingestion_id"
                                    ],
                                ),
                            )

                        conn.execute(
                            """
                            UPDATE CallGroups
                            SET group_status=
                                'pending_script_resolution',
                                last_error=?,
                                updated_at=?
                            WHERE call_group_id=?
                            """,
                            (
                                analysis.get(
                                    "calibration_selection_reason"
                                ),
                                utc_now(),
                                group_id,
                            ),
                        )

                        conn.commit()

                        stats[
                            "requeued"
                        ] += 1

                    else:
                        # ---------------------------------
                        # RESOLVED AGENT
                        # ---------------------------------

                        if analysis.get(
                            "agent_name"
                        ):
                            metadata[
                                "agent_name"
                            ] = analysis[
                                "agent_name"
                            ]

                        # ---------------------------------
                        # RESOLVE CLIENT
                        # ---------------------------------

                        if not metadata.get(
                            "client"
                        ):
                            if analysis.get(
                                "selected_calibration"
                            ):
                                metadata[
                                    "selected_calibration"
                                ] = analysis[
                                    "selected_calibration"
                                ]

                            (
                                client_name,
                                client_method,
                            ) = resolve_client(
                                metadata,
                                transcript,
                            )

                            metadata[
                                "client"
                            ] = client_name

                            metadata[
                                "client_resolution_method"
                            ] = client_method

                            if (
                                client_name
                                == "Unmapped Client"
                            ):
                                analysis.setdefault(
                                    "review_required",
                                    True,
                                )

                                analysis[
                                    "unmapped_client"
                                ] = True

                        # ---------------------------------
                        # SAVE SUCCESSFUL EVALUATION
                        # ---------------------------------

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

                        stats[
                            "groups_graded"
                        ] += 1

            # ---------------------------------------------
            # TEMPORARY GRADING PROVIDER FAILURE
            # ---------------------------------------------

            except (
                APIConnectionError,
                APITimeoutError,
                InternalServerError,
                RateLimitError,
            ) as exc:
                error = (
                    "Temporary grading provider "
                    f"failure: {exc}"
                )

                requeue_group(
                    conn,
                    group_id,
                    error,
                )

                stats[
                    "groups_requeued"
                ] += 1

            # ---------------------------------------------
            # OTHER GRADING FAILURE
            # ---------------------------------------------

            except Exception as exc:
                error_result = (
                    grading_failure_result(
                        transcript,
                        metadata,
                        exc,
                    )
                )

                save_evaluation(
                    conn,
                    group_id,
                    metadata,
                    transcript,
                    error_result,
                )

                print(
                    json.dumps({
                        "event":
                            "grading_failed",
                        "call_group_id":
                            group_id,
                        "grading_status":
                            "REVIEW_REQUIRED",
                        "error_type":
                            type(exc).__name__,
                    }),
                    flush=True,
                )

                finish_group(
                    conn,
                    group_id,
                    error=(
                        f"{type(exc).__name__}: "
                        f"{exc}"
                    )[:1000],
                )

                stats[
                    "groups_failed"
                ] += 1

        # -------------------------------------------------
        # BACKUP COMPLETED RECORDINGS
        # -------------------------------------------------

        backup_stats = (
            backup_pending_recordings(
                conn,
                limit=max(
                    1,
                    limit * 3,
                ),
            )
        )

        stats[
            "backups_selected"
        ] = backup_stats[
            "selected"
        ]

        stats[
            "backed_up"
        ] = backup_stats[
            "backed_up"
        ]

        stats[
            "backups_failed"
        ] = backup_stats[
            "failed"
        ]

        return stats

    finally:
        conn.close()