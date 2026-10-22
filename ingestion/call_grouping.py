"""Deterministic conversation grouping for individually recorded call legs."""
from __future__ import annotations
import hashlib
import json
import logging
import re
import uuid
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from config import CALL_GROUP_GAP_MINUTES, CALL_GROUP_QUIET_MINUTES, GRADING_MAX_ATTEMPTS
from db import utc_now
from transcript_segments import canonicalize_segments
log = logging.getLogger(__name__)
RELIABLE_IDENTIFIERS = (('linkedid', 'source_linkedid'), ('interaction_id', 'source_interaction_id'), ('session_id', 'source_session_id'), ('conversation_id', 'source_conversation_id'))

def normalize_phone(value: str | None) -> str | None:
    digits = re.sub('\\D', '', value or '')
    if len(digits) == 11 and digits.startswith('1'):
        digits = digits[1:]
    return digits if len(digits) >= 7 else None

def normalize_agent(value: str | int | None) -> str | None:
    normalized = re.sub('[^a-z0-9]', '', str(value or '').casefold())
    return normalized or None

def parse_timestamp(value: str | datetime | None) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            return None
    else:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)

def deterministic_group_id(source: str, identifier_type: str, value: str) -> str:
    digest = hashlib.sha256(f'{source}\x1f{identifier_type}\x1f{value}'.encode('utf-8')).hexdigest()[:32]
    return f'cg-{digest}'

def _recording_end(
    start: datetime | None,
    metadata: dict,
) -> datetime | None:
    explicit: datetime | None = parse_timestamp(
        metadata.get("call_ended_at")
    )

    if explicit is not None:
        if start is None or explicit >= start:
            return explicit

    raw_duration: Any = metadata.get("audio_duration_seconds")

    if raw_duration is None:
        raw_duration = metadata.get("duration")

    duration: float | None = None

    if not isinstance(raw_duration, bool):
        try:
            candidate: float = float(raw_duration)

            if math.isfinite(candidate) and candidate >= 0:
                duration = candidate
        except (TypeError, ValueError, OverflowError):
            duration = None

    if start is not None and duration is not None:
        return start + timedelta(seconds=duration)

    return None


def assign_recording_to_group(
    conn,
    row,
    metadata: dict,
    *,
    processing_token: str,
) -> tuple[str, str]:
    """Check recording ownership and lock it while assigning its group."""
    if not processing_token:
        raise RuntimeError("Recording has no processing ownership token")

    try:
        row_lock: str = ""

        if conn.backend == "postgres":
            conn.execute("BEGIN")
            row_lock = " FOR UPDATE"
        else:
            conn.execute("BEGIN IMMEDIATE")

        owned_recording = conn.execute(
            """SELECT ingestion_id
               FROM IngestedRecordings
               WHERE ingestion_id=?
                 AND processing_token=?
                 AND status IN ('transcribing', 'processing')"""
            + row_lock,
            (
                row["ingestion_id"],
                processing_token,
            ),
        ).fetchone()

        if owned_recording is None:
            raise RuntimeError(
                "Processing ownership expired; recording was not grouped"
            )

        if conn.backend == "postgres":
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(?))",
                ("qa-grouping:" + str(row["source"]),),
            )

        result: tuple[str, str] = _assign_recording_to_group(
            conn,
            row,
            metadata,
        )

        conn.commit()
        return result

    except Exception:
        conn.rollback()
        raise


def _assign_recording_to_group(conn, row, metadata: dict) -> tuple[str, str]:
    """Assign one persisted recording exactly once and return group ID/reason."""
    existing = conn.execute('SELECT call_group_id FROM CallGroupRecordings WHERE ingestion_id=?', (row['ingestion_id'],)).fetchone()
    if existing:
        return (existing['call_group_id'], 'Recording already belongs to this group.')
    source = str(row['source'])
    start = parse_timestamp(metadata.get('call_started_at') or row['call_started_at'])
    end = _recording_end(start, metadata)
    phone = normalize_phone(metadata.get('lead_phone') or row['lead_phone'])
    agent = normalize_agent(metadata.get('agent_id') or metadata.get('agent_username') or row['agent_username'])
    reliable_type: str | None = None
    reliable_value: str | None = None
    is_identifier_found: bool = False

    for identifier_type, column in RELIABLE_IDENTIFIERS:
        if not is_identifier_found:
            value: Any = metadata.get(identifier_type) or row[column]

            if value is not None:
                candidate_value: str = str(value).strip()

                if candidate_value:
                    reliable_type = identifier_type
                    reliable_value = candidate_value
                    is_identifier_found = True

    now = utc_now()


# -- rejects boolean, fractional, and negative numbers
    segment_number: int | None = None
    raw_segment_number: Any = metadata.get("segment_number")

    if (
            raw_segment_number is not None
            and not isinstance(raw_segment_number, bool)
    ):
        try:
            candidate_number: int = int(str(raw_segment_number).strip())

            if candidate_number > 0:
                segment_number = candidate_number
        except (TypeError, ValueError, OverflowError):
            segment_number = None

    # Validate the expected number of recording segments
    expected: int | None = None
    raw_expected: Any = metadata.get("total_segments")

    if (
            raw_expected is not None
            and not isinstance(raw_expected, bool)
    ):
        try:
            candidate_expected: int = int(str(raw_expected).strip())

            if candidate_expected > 0:
                expected = candidate_expected
        except (TypeError, ValueError, OverflowError):
            expected = None


    quiet_minutes = 0 if source == 'dashboard_upload' else CALL_GROUP_QUIET_MINUTES
    quiet_until = (datetime.now(timezone.utc) + timedelta(minutes=quiet_minutes)).isoformat()


    if reliable_value:
        group_id = deterministic_group_id(source, reliable_type, reliable_value)
        method = 'source_identifier'
        reason = f'Grouped by reliable source {reliable_type}.'
    elif phone and agent and start and end:
        conversation_date = start.date().isoformat()
        cutoff_before = (start - timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        cutoff_after = (end + timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        match = conn.execute("SELECT call_group_id FROM CallGroups\n               WHERE source=? AND grouping_method='fallback'\n                 AND normalized_caller_phone=? AND normalized_agent_id=?\n                 AND conversation_date=?\n                 AND last_segment_ended_at >= ?\n                 AND first_segment_started_at <= ?\n               ORDER BY last_segment_ended_at DESC LIMIT 1", (source, phone, agent, conversation_date, cutoff_before, cutoff_after)).fetchone()
        group_id = match['call_group_id'] if match else f'cg-{uuid.uuid4().hex}'
        method = 'fallback'
        reason = 'Grouped by normalized caller, agent, date, and configured time gap.' if match else 'Started fallback group; no matching caller/agent/date/time group existed.'
    else:
        stable_value = str(row['record_id'] or row['remote_path'] or row['ingestion_id'])
        group_id = deterministic_group_id(source, 'isolated_recording', stable_value)
        method = 'isolated'
        missing = [name for name, value in (('caller', phone), ('agent', agent), ('timestamp', start)) if not value]
        reason = 'Recording isolated because fallback metadata is missing: ' + ', '.join(missing)
    conversation_date = start.date().isoformat() if start else None
    conn.execute("INSERT INTO CallGroups\n           (call_group_id, source, source_conversation_id, source_identifier_type,\n            grouping_method, grouping_reason, normalized_caller_phone,\n            normalized_agent_id, conversation_date, first_segment_started_at,\n            last_segment_ended_at, latest_segment_received_at,\n            expected_segment_count, group_status, ready_after, created_at, updated_at)\n           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'accumulating',?,?,?)\n           ON CONFLICT(call_group_id) DO UPDATE SET\n            first_segment_started_at=CASE\n              WHEN excluded.first_segment_started_at < CallGroups.first_segment_started_at\n                OR CallGroups.first_segment_started_at IS NULL\n              THEN excluded.first_segment_started_at ELSE CallGroups.first_segment_started_at END,\n            last_segment_ended_at=CASE\n              WHEN excluded.last_segment_ended_at > CallGroups.last_segment_ended_at\n                OR CallGroups.last_segment_ended_at IS NULL\n              THEN excluded.last_segment_ended_at ELSE CallGroups.last_segment_ended_at END,\n            latest_segment_received_at=excluded.latest_segment_received_at,\n          expected_segment_count=CASE WHEN CallGroups.expected_segment_count IS NULL OR excluded.expected_segment_count > CallGroups.expected_segment_count THEN excluded.expected_segment_count ELSE CallGroups.expected_segment_count END, \n            group_status='accumulating', ready_after=excluded.ready_after,\n            grouping_reason=excluded.grouping_reason, updated_at=excluded.updated_at", (group_id, source, reliable_value, reliable_type, method, reason, phone, agent, conversation_date, start.isoformat() if start else None, end.isoformat() if end else None, now, expected, quiet_until, now, now))
    conn.execute(
        """INSERT INTO CallGroupRecordings
           (call_group_id, ingestion_id, segment_order, created_at)
           VALUES (?, ?, ?, ?)""",
        (
            group_id,
            row["ingestion_id"],
            segment_number,
            now,
        ),
    )
    conn.execute('UPDATE IngestedRecordings SET call_group_id=?, call_ended_at=?,\n           normalized_caller_phone=?, normalized_agent_id=?, updated_at=?\n           WHERE ingestion_id=?', (group_id, end.isoformat() if end else None, phone, agent, now, row['ingestion_id']))
    log.info('call_group_id=%s recording_id=%s reason=%s', group_id, row['record_id'], reason)
    return (group_id, reason)

def store_segment_transcript(
    conn,
    ingestion_id: int,
    transcript: str,
    transcription_result: Any = None,
    *,
    processing_token: str,
) -> bool:
    """Save the transcript only while this worker owns the recording."""
    if not processing_token:
        return False

    provider: str | None = getattr(
        transcription_result, "provider", None
    )
    model: str | None = getattr(
        transcription_result, "model", None
    )
    language: str | None = getattr(
        transcription_result, "language", None
    )
    confidence: float | None = getattr(
        transcription_result, "confidence", None
    )
    is_fallback_used: bool = bool(
        getattr(transcription_result, "fallback_used", False)
    )

    raw_segments: list[dict] = []

    if transcription_result is not None:
        raw_segments = transcription_result.segments_as_dicts()

    segments: list[dict] = canonicalize_segments(raw_segments)
    now: str = utc_now()

    try:
        cursor = conn.execute(
            """UPDATE IngestedRecordings
               SET transcription_text=?,
                   transcription_status='completed',
                   transcribed_at=?,
                   transcription_provider=?,
                   transcription_model=?,
                   transcription_segments_json=?,
                   transcription_language=?,
                   transcription_fallback_used=?,
                   transcription_confidence=?,
                   updated_at=?
               WHERE ingestion_id=?
                 AND processing_token=?
                 AND status IN ('transcribing', 'processing')""",
            (
                transcript,
                now,
                provider,
                model,
                json.dumps(segments),
                language,
                int(is_fallback_used),
                confidence,
                now,
                ingestion_id,
                processing_token,
            ),
        )

        is_transcript_stored: bool = cursor.rowcount == 1

        if is_transcript_stored:
            conn.commit()
            log.info(
                "transcript_segments "
                "ingestion_id=%s returned=%d stored_nonempty=%d",
                ingestion_id,
                len(raw_segments),
                len(segments),
            )
        else:
            conn.rollback()

        return is_transcript_stored

    except Exception:
        conn.rollback()
        raise


def _clock(seconds) -> str:
    try:
        total = max(0, round(float(seconds or 0)))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{secs:02d}'

def _timestamped_transcript(
    row: Any,
    offset_seconds: float,
) -> tuple[str, float]:
    """Render valid stored segments in 30-second evidence windows."""
    if not math.isfinite(offset_seconds) or offset_seconds < 0:
        raise ValueError("Invalid recording timestamp offset")

    try:
        segments: Any = json.loads(
            row["transcription_segments_json"] or "[]"
        )
    except (TypeError, ValueError):
        segments = []

    if not isinstance(segments, list):
        segments = []

    usable: list[dict] = canonicalize_segments(segments)
    lines: list[str] = []
    words: list[str] = []
    window_start: float | None = None
    active_speaker: str | None = None
    maximum_end: float = 0.0

    def flush() -> None:
        if words and window_start is not None:
            speaker_prefix: str = (
                f"{active_speaker}: " if active_speaker else ""
            )
            lines.append(
                f"[{_clock(offset_seconds + window_start)}] "
                f"{speaker_prefix}{' '.join(words)}"
            )

    for item in usable:
        start: float | None = None
        end: float | None = None

        raw_start: Any = item.get("start_seconds")
        raw_end: Any = item.get("end_seconds")

        if (
            not isinstance(raw_start, bool)
            and not isinstance(raw_end, bool)
        ):
            try:
                start = float(raw_start)
                end = float(raw_end)
            except (TypeError, ValueError, OverflowError):
                start = None
                end = None

        is_valid_segment: bool = (
            start is not None
            and end is not None
            and math.isfinite(start)
            and math.isfinite(end)
            and start >= 0
            and end > start
        )

        if is_valid_segment:
            text: str = str(item.get("text") or "").strip()

            if text:
                maximum_end = max(maximum_end, end)
                speaker: str = str(
                    item.get("speaker_label") or "Unknown speaker"
                ).strip()

                is_new_window: bool = (
                    bool(words)
                    and (
                        speaker != active_speaker
                        or (
                            window_start is not None
                            and start - window_start >= 30
                        )
                    )
                )

                if is_new_window:
                    flush()
                    words = []
                    window_start = None

                if window_start is None:
                    window_start = start
                    active_speaker = speaker

                words.append(text)

    flush()

    if lines:
        return "\n".join(lines), maximum_end

    return str(row["transcription_text"] or ""), 0.0


def claim_ready_groups(conn, limit: int) -> list[Any]:
    """Atomically claim complete groups and return their grading tokens."""
    if limit <= 0:
        return []

    now: str = utc_now()
    claimed_rows: list[Any] = []

    try:
        lock: str = ""

        if conn.backend == "postgres":
            conn.execute("BEGIN")
            lock = " FOR UPDATE SKIP LOCKED"
        else:
            conn.execute("BEGIN IMMEDIATE")

        rows: list[Any] = conn.execute(
            """SELECT g.*
               FROM CallGroups g
               WHERE g.group_status IN ('accumulating', 'grade_failed')
                 AND COALESCE(g.grading_attempts, 0) < ?
                 AND (g.group_status <> 'grade_failed' OR g.ready_after <= ?)
                 AND EXISTS (
                     SELECT 1
                     FROM CallGroupRecordings m
                     WHERE m.call_group_id = g.call_group_id
                 )
                 AND NOT EXISTS (
                     SELECT 1
                     FROM CallGroupRecordings m
                     JOIN IngestedRecordings r
                       ON r.ingestion_id = m.ingestion_id
                     WHERE m.call_group_id = g.call_group_id
                       AND (
                           COALESCE(r.transcription_status, '') <> 'completed'
                           OR r.processing_token IS NOT NULL
                       )
                 )
                 AND (
                     (
                         g.expected_segment_count > 0
                         AND g.expected_segment_count <= (
                             SELECT COUNT(*)
                             FROM CallGroupRecordings m
                             WHERE m.call_group_id = g.call_group_id
                         )
                     )
                     OR (
                         g.expected_segment_count IS NULL
                         AND g.ready_after <= ?
                     )
                 )
               ORDER BY g.ready_after
               LIMIT ?"""
            + lock,
            (
                GRADING_MAX_ATTEMPTS,
                now,
                now,
                limit,
            ),
        ).fetchall()

        for row in rows:
            group_id: str = row["call_group_id"]
            grading_token: str = uuid.uuid4().hex

            cursor = conn.execute(
                """UPDATE CallGroups
                   SET group_status='grading',
                       grading_attempts=COALESCE(grading_attempts, 0)+1,
                       grading_token=?,
                       updated_at=?
                   WHERE call_group_id=?
                     AND group_status IN ('accumulating', 'grade_failed')""",
                (
                    grading_token,
                    now,
                    group_id,
                ),
            )

            if cursor.rowcount != 1:
                raise RuntimeError(
                    f"Could not claim grading group: {group_id}"
                )

            claimed_row = conn.execute(
                """SELECT *
                   FROM CallGroups
                   WHERE call_group_id=?
                     AND grading_token=?
                     AND group_status='grading'""",
                (
                    group_id,
                    grading_token,
                ),
            ).fetchone()

            if claimed_row is None:
                raise RuntimeError(
                    f"Claimed grading group could not be retrieved: {group_id}"
                )

            claimed_rows.append(claimed_row)

        conn.commit()
        return claimed_rows

    except Exception:
        conn.rollback()
        raise

def requeue_grading(conn, call_group_id: str, grading_token: str, retry_seconds: float) -> bool:
    """Release a transient provider failure without consuming the grading budget."""
    retry_at = (datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)).isoformat()
    try:
        cursor = conn.execute(
            """UPDATE CallGroups SET group_status='grade_failed', grading_token=NULL,
               grading_attempts=CASE WHEN grading_attempts>0 THEN grading_attempts-1 ELSE 0 END,
               ready_after=?, updated_at=?, last_error='Transient grading provider failure; retry scheduled'
               WHERE call_group_id=? AND grading_token=? AND group_status='grading'""",
            (retry_at, utc_now(), call_group_id, grading_token),
        )
        owned = cursor.rowcount == 1
        if owned:
            conn.commit()
        else:
            conn.rollback()
        return owned
    except Exception:
        conn.rollback()
        raise


def recover_stale_grading(conn, stale_minutes: int) -> int:
    """Release expired grading claims while preserving attempt counts."""
    if stale_minutes <= 0:
        raise ValueError("stale_minutes must be positive")

    now: datetime = datetime.now(timezone.utc)
    cutoff: str = (
        now - timedelta(minutes=stale_minutes)
    ).isoformat()

    try:
        cursor = conn.execute(
            """UPDATE CallGroups
               SET group_status='grade_failed',
                   grading_token=NULL,
                   last_error='Grading lease expired; retry required',
                   updated_at=?
               WHERE group_status='grading'
                 AND updated_at < ?""",
            (
                now.isoformat(),
                cutoff,
            ),
        )

        recovered_count: int = cursor.rowcount
        conn.commit()
        return recovered_count

    except Exception:
        conn.rollback()
        raise

def combined_group_transcript(conn, call_group_id: str) -> tuple[str, list, dict]:
    rows = conn.execute(
        """SELECT r.*, m.segment_order
           FROM CallGroupRecordings m
           JOIN IngestedRecordings r
             ON r.ingestion_id=m.ingestion_id
           WHERE m.call_group_id=?
           ORDER BY
               CASE
                   WHEN COALESCE(m.segment_order, r.segment_number)
                        IS NULL THEN 1
                   ELSE 0
               END,
               COALESCE(m.segment_order, r.segment_number),
               CASE WHEN r.call_started_at IS NULL THEN 1 ELSE 0 END,
               r.call_started_at,
               r.ingestion_id""",
        (call_group_id,),
    ).fetchall()


    sections = []
    combined_segments = []
    recording_offset = 0.0
    audio_durations_complete = bool(rows)
    total_audio_duration = 0.0
    for index, row in enumerate(rows, 1):
        recording_id = row['record_id'] or row['ingestion_id']
        segment_number: int = (
                row["segment_order"] or row["segment_number"] or index
        )
        try:
            source_metadata: Any = json.loads(
                row["metadata_json"] or "{}"
            )

            if not isinstance(source_metadata, dict):
                raise ValueError("Recording metadata must be an object")

            raw_duration: Any = source_metadata.get(
                "audio_duration_seconds"
            )

            if isinstance(raw_duration, bool):
                raise ValueError("Recording duration cannot be boolean")

            audio_duration: float = float(raw_duration)

        except (TypeError, ValueError, OverflowError):
            audio_duration = None

        if audio_duration is None or not math.isfinite(audio_duration) or audio_duration <= 0:
            # Recover from the recording itself, never a speech endpoint or dialer
            # call duration. Do not mutate ingestion metadata during a grade read.
            from audio_validation import AudioValidationError, probe_audio_format
            try:
                audio_duration = probe_audio_format(row['local_path']).duration_seconds
            except (AudioValidationError, TypeError, ValueError, OSError) as exc:
                raise ValueError(
                    f"Full audio duration is unavailable for recording {recording_id}; "
                    "recover the recording before grading."
                ) from exc

        try:
            stored_segments = json.loads(row['transcription_segments_json'] or '[]')
        except (TypeError, json.JSONDecodeError):
            stored_segments = []
        canonical_stored = canonicalize_segments(stored_segments)
        # Whisper boundaries use 20 ms frames. Permit only the existing half-
        # second tolerance plus one frame, clipping the endpoint to actual audio.
        # Larger overruns or speech starting beyond EOF remain a hard failure.
        for stored in canonical_stored:
            end = stored['end_seconds']
            if end > audio_duration:
                if end > audio_duration + 0.52 or stored['start_seconds'] >= audio_duration:
                    raise ValueError(f"Transcript timestamps exceed the audio duration for recording {recording_id}")
                stored['end_seconds'] = audio_duration
                stored['audio_boundary_clipped_seconds'] = end - audio_duration
        rendered_row = dict(row)
        rendered_row['transcription_segments_json'] = json.dumps(canonical_stored)
        rendered, segment_duration = _timestamped_transcript(rendered_row, recording_offset)
        for stored in canonical_stored:
            local_start: float | None = None
            local_end: float | None = None
            raw_start: Any = stored.get("start_seconds")
            raw_end: Any = stored.get("end_seconds")

            if (
                    not isinstance(raw_start, bool)
                    and not isinstance(raw_end, bool)
            ):
                try:
                    local_start = float(raw_start)
                    local_end = float(raw_end)
                except (TypeError, ValueError, OverflowError):
                    local_start = None
                    local_end = None

            is_valid_segment: bool = (
                    local_start is not None
                    and local_end is not None
                    and math.isfinite(local_start)
                    and math.isfinite(local_end)
                    and local_start >= 0
                    and local_end > local_start
            )

            if is_valid_segment:
                text: str = str(stored.get("text") or "").strip()

                if text:
                    combined_segments.append({
                        **({"speaker_role_reviewed": stored["speaker_role_reviewed"]}
                           if "speaker_role_reviewed" in stored else {}),
                        **({"audio_boundary_clipped_seconds": stored["audio_boundary_clipped_seconds"]}
                           if "audio_boundary_clipped_seconds" in stored else {}),
                        "ingestion_id": row["ingestion_id"],
                        "recording_id": recording_id,
                        "start": recording_offset + local_start,
                        "end": recording_offset + local_end,
                        "recording_start_seconds": local_start,
                        "text": text,
                        "speaker": (
                                stored.get("speaker_label")
                                or "Unknown speaker"
                        ),
                        "speaker_id": stored.get("speaker_id"),
                        "speaker_role": stored.get("speaker_role"),
                        "speaker_label": stored.get("speaker_label"),
                        "confidence": stored.get("confidence"),
                        **({"contextual_role": stored["contextual_role"]} if stored.get("contextual_role") else {}),
                        "words": (
                            stored["words"]
                            if isinstance(stored.get("words"), list)
                            else []
                        ),
                    })

        sections.append(
            f"--- Segment {segment_number} "
            f"| recording_id={recording_id} "
            f"| agent={row['agent_username'] or 'unknown'} "
            f"| started={row['call_started_at'] or 'unknown'} ---\n"
            f"{rendered}"
        )



        if segment_duration > audio_duration + 0.5:
            raise ValueError(
                f"Transcript timestamps exceed the audio duration "
                f"for recording {recording_id}"
            )

        total_audio_duration += audio_duration
        recording_offset += audio_duration

# -- helper method to get the metadata from the recording
    def row_duration(row: Any) -> float:
        source_metadata: dict[str, Any] = row_metadata(row)
        raw_duration: Any = source_metadata.get("audio_duration_seconds")

        if raw_duration is None:
            raw_duration = source_metadata.get("duration")

        if raw_duration is not None and not isinstance(raw_duration, bool):
            try:
                duration: float = float(raw_duration)

                if math.isfinite(duration) and duration >= 0:
                    return duration
            except (TypeError, ValueError, OverflowError):
                pass

        started = parse_timestamp(row["call_started_at"])
        ended = parse_timestamp(row["call_ended_at"])

        if started is not None and ended is not None:
            return max(0.0, (ended - started).total_seconds())

        return 0.0

    def row_metadata(row: Any) -> dict[str, Any]:
        try:
            value: Any = json.loads(row["metadata_json"] or "{}")
        except (TypeError, ValueError):
            return {}

        if isinstance(value, dict):
            return value

        return {}

    final_segment_metadata = row_metadata(rows[-1]) if rows else {}
    agent_usernames = list(dict.fromkeys((str(row['agent_username']).strip() for row in rows if row['agent_username'])))
    transfer_destinations = list(dict.fromkeys((str(value).strip() for row in rows for value in (row_metadata(row).get('transfer_ext'),) if value not in (None, ''))))
    transfer_received = any((bool(row_metadata(row).get('transfer_received')) for row in rows))
    is_transfer = (
            len(agent_usernames) > 1
            or bool(transfer_destinations)
            or transfer_received
    )
    two_agent_conversation = len(agent_usernames) > 1
    metadata = {'call_group_id': call_group_id, 'uuid': call_group_id, 'agent_username': next((r['agent_username'] for r in rows if r['agent_username']), None), 'metadata_agent_name': next((row_metadata(row).get('metadata_agent_name') for row in rows if row_metadata(row).get('metadata_agent_name')), None), 'agent_name': next((row_metadata(row).get('agent_name') or row_metadata(row).get('metadata_agent_name') for row in rows if row_metadata(row).get('agent_name') or row_metadata(row).get('metadata_agent_name')), None), 'agent_correlation_status': next((row_metadata(row).get('agent_correlation_status') for row in rows if row_metadata(row).get('agent_correlation_status')), 'PENDING'), 'agent_correlation_method': next((row_metadata(row).get('agent_correlation_method') for row in rows if row_metadata(row).get('agent_correlation_method')), None), 'agent_correlation_reason': next((row_metadata(row).get('agent_correlation_reason') for row in rows if row_metadata(row).get('agent_correlation_reason')), 'awaiting_source_metadata'), 'lead_phone': next((r['lead_phone'] for r in rows if r['lead_phone']), None), 'call_date': next(((r['call_started_at'] or '')[:10] for r in rows if r['call_started_at']), None), 'duration': sum((row_duration(row) for row in rows)), 'recording_ids': [r['record_id'] or str(r['ingestion_id']) for r in rows], 'recording_id': rows[0]['record_id'] if rows else None, 'recording_segment_count': len(rows), 'transcript_status': 'completed' if rows and all((r['transcription_status'] == 'completed' for r in rows)) else 'incomplete', 'transcript_length': len('\n\n'.join(sections)), 'transcription_model': next((r['transcription_model'] for r in rows if r['transcription_model']), None), 'transcription_provider': next((r['transcription_provider'] for r in rows if r['transcription_provider']), None), 'timestamp_segments': combined_segments, 'transcript_segment_text_missing': any((bool(json.loads(r['transcription_segments_json'] or '[]')) and (not canonicalize_segments(json.loads(r['transcription_segments_json'] or '[]'))) for r in rows)), 'timestamp_source': 'stored_whisper_segments', 'agent_usernames': agent_usernames, 'is_transfer': is_transfer, 'two_agent_conversation': two_agent_conversation, 'transfer_context': 'This is a transferred call. Two agents may speak to each other during the handoff; do not treat agent-to-agent statements as customer answers.' if two_agent_conversation else 'The dialer confirmed that the agent received this inbound transfer.' if transfer_received else None, 'transfer_ext': transfer_destinations[-1] if transfer_destinations else 'Transferred call; two agents speaking during handoff' if is_transfer else None, 'source_program': next((row_metadata(row).get('source_program') for row in rows if row_metadata(row).get('source_program')), None), 'call_direction': final_segment_metadata.get('call_direction'), 'inbound_call': bool(final_segment_metadata.get('inbound_call')), 'inbound_answered': bool(final_segment_metadata.get('inbound_answered')), 'transfer_received': transfer_received, 'transfer_evidence': final_segment_metadata.get('transfer_evidence')}
    for key in ('source_dialer', 'vicidial_system', 'dialer_source', 'source_color', 'user_group', 'team', 'database_program', 'program', 'campaign', 'campaign_id', 'list_id', 'transfer_status', 'disposition', 'audio_format', 'audio_duration_seconds', 'audio_validation_status', 'transcript_word_count', 'script_name', 'recording_source', 'filename_loan_hint', 'loan_hint_reliable'):
        value = next((row_metadata(row).get(key) for row in rows if row_metadata(row).get(key) not in (None, '')), None)
        if value not in (None, ''):
            metadata[key] = value
        # Call-ending details come from the final recording.
    for key in (
            "hangup_disposition", "hangup_cause", "termination_reason",
            "call_status", "disconnected_by", "hangup_party",
            "hangup_source", "hangup", "answered_status",
            "voicemail_detected",
    ):
        value = final_segment_metadata.get(key)
        if value not in (None, ""):
            metadata[key] = value

        # These flags describe the entire recording group.
    segment_metadata = [row_metadata(row) for row in rows]

    for key in (
            "transcript_complete", "recording_incomplete",
            "audio_usable", "duplicate_recording",
    ):
        metadata.pop(key, None)

    # Completeness requires an explicit True for every recording.
    transcript_flags = [
        item.get("transcript_complete")
        for item in segment_metadata
    ]
    if any(value is False for value in transcript_flags):
        metadata["transcript_complete"] = False
    elif transcript_flags and all(value is True for value in transcript_flags):
        metadata["transcript_complete"] = True

    # Any incomplete recording makes the group incomplete.
    incomplete_flags = [
        item.get("recording_incomplete")
        for item in segment_metadata
    ]
    if any(value is True for value in incomplete_flags):
        metadata["recording_incomplete"] = True
    elif incomplete_flags and all(value is False for value in incomplete_flags):
        metadata["recording_incomplete"] = False

    audio_flags = [
        item.get("audio_usable")
        for item in segment_metadata
    ]
    if any(value is False for value in audio_flags):
        metadata["audio_usable"] = False
    elif audio_flags and all(value is True for value in audio_flags):
        metadata["audio_usable"] = True

    duplicate_flags: list[Any] = [
        item.get("duplicate_recording")
        for item in segment_metadata
    ]

    if any(value is True for value in duplicate_flags):
        metadata["duplicate_recording"] = True
    elif duplicate_flags and all(
            value is False for value in duplicate_flags
    ):
        metadata["duplicate_recording"] = False

    metadata["combined_timeline_seconds"] = recording_offset
    metadata["audio_duration_seconds"] = (
        total_audio_duration if audio_durations_complete else None
    )

    transcript: str = "\n\n".join(sections)

    return transcript, rows, metadata

def finish_group(
    conn,
    call_group_id: str,
    error: str | None = None,
    *,
    grading_token: str,
) -> bool:
    """Finish a group only while this worker owns its grading claim."""
    if not grading_token:
        return False

    now: str = utc_now()
    group_status: str = "grade_failed" if error else "completed"
    recording_status: str = "failed" if error else "completed"

    try:
        cursor = conn.execute(
            """UPDATE CallGroups
               SET group_status=?,
                   last_error=?,
                   grading_token=NULL,
                   updated_at=?
               WHERE call_group_id=?
                 AND grading_token=?
                 AND group_status='grading'""",
            (
                group_status,
                error,
                now,
                call_group_id,
                grading_token,
            ),
        )

        is_group_finished: bool = cursor.rowcount == 1

        if is_group_finished:
            conn.execute(
                """UPDATE IngestedRecordings
                   SET status=?, last_error=?, updated_at=?
                   WHERE ingestion_id IN (
                       SELECT ingestion_id
                       FROM CallGroupRecordings
                       WHERE call_group_id=?
                   )
                     AND processing_token IS NULL
                     AND status='grading'""",
                (
                    recording_status,
                    error,
                    now,
                    call_group_id,
                ),
            )
            conn.commit()
        else:
            conn.rollback()

        return is_group_finished

    except Exception:
        conn.rollback()
        raise