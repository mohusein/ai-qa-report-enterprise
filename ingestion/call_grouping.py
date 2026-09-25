"""Deterministic conversation grouping for individually recorded call legs."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from config import CALL_GROUP_GAP_MINUTES, CALL_GROUP_QUIET_MINUTES
from db import utc_now
from transcript_segments import canonicalize_segments
<<<<<<< HEAD

log = logging.getLogger(__name__)

RELIABLE_IDENTIFIERS = (
    ("linkedid", "source_linkedid"),
    ("interaction_id", "source_interaction_id"),
    ("session_id", "source_session_id"),
    ("conversation_id", "source_conversation_id"),
)


def normalize_phone(value: str | None) -> str | None:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) >= 7 else None


def normalize_agent(value: str | int | None) -> str | None:
    normalized = re.sub(r"[^a-z0-9]", "", str(value or "").casefold())
    return normalized or None


def parse_timestamp(value: str | datetime | None) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def deterministic_group_id(source: str, identifier_type: str, value: str) -> str:
    digest = hashlib.sha256(
        f"{source}\x1f{identifier_type}\x1f{value}".encode("utf-8")
    ).hexdigest()[:32]
    return f"cg-{digest}"


def _recording_end(start: datetime | None, metadata: dict) -> datetime | None:
    explicit = parse_timestamp(metadata.get("call_ended_at"))
    if explicit:
        return explicit
    try:
        duration = max(0, int(metadata.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    return start + timedelta(seconds=duration) if start else None


def assign_recording_to_group(conn, row, metadata: dict) -> tuple[str, str]:
    """Assign one persisted recording exactly once and return group ID/reason."""
    existing = conn.execute(
        "SELECT call_group_id FROM CallGroupRecordings WHERE ingestion_id=?",
        (row["ingestion_id"],),
    ).fetchone()
    if existing:
        return existing["call_group_id"], "Recording already belongs to this group."

    source = str(row["source"])
    start = parse_timestamp(metadata.get("call_started_at") or row["call_started_at"])
    end = _recording_end(start, metadata)
    phone = normalize_phone(metadata.get("lead_phone") or row["lead_phone"])
    agent = normalize_agent(
        metadata.get("agent_id") or metadata.get("agent_username") or row["agent_username"]
    )
    reliable_type = reliable_value = None
    for identifier_type, column in RELIABLE_IDENTIFIERS:
        value = metadata.get(identifier_type) or row[column]
        if value not in (None, ""):
            reliable_type, reliable_value = identifier_type, str(value).strip()
            break

    now = utc_now()
    expected = metadata.get("total_segments")
    try:
        expected = int(expected) if expected else None
    except (TypeError, ValueError):
        expected = None
    # Browser uploads are complete, known inputs. A standalone upload can be
    # graded immediately, while an explicitly segmented upload becomes ready
    # as soon as its expected member count is present. Discovery sources retain
    # the quiet window because another call leg may still arrive later.
    quiet_minutes = 0 if source == "dashboard_upload" else CALL_GROUP_QUIET_MINUTES
    quiet_until = (
        datetime.now(timezone.utc) + timedelta(minutes=quiet_minutes)
    ).isoformat()


    segment_number = metadata.get("segment_number")

    try:
        segment_number = int(segment_number) if segment_number is not None else None
    except (TypeError, ValueError):
        segment_number = None

    if reliable_value:
        group_id = deterministic_group_id(source, reliable_type, reliable_value)
        method = "source_identifier"
        reason = f"Grouped by reliable source {reliable_type}."
    elif phone and agent and start and end:
        conversation_date = start.date().isoformat()
        cutoff_before = (start - timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        cutoff_after = (end + timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        match = conn.execute(
            """SELECT call_group_id FROM CallGroups
               WHERE source=? AND grouping_method='fallback'
                 AND normalized_caller_phone=? AND normalized_agent_id=?
                 AND conversation_date=?
                 AND last_segment_ended_at >= ?
                 AND first_segment_started_at <= ?
               ORDER BY last_segment_ended_at DESC LIMIT 1""",
            (source, phone, agent, conversation_date, cutoff_before, cutoff_after),
        ).fetchone()
        group_id = match["call_group_id"] if match else f"cg-{uuid.uuid4().hex}"
        method = "fallback"
        reason = (
            "Grouped by normalized caller, agent, date, and configured time gap."
            if match else
            "Started fallback group; no matching caller/agent/date/time group existed."
        )
    else:
        stable_value = str(row["record_id"] or row["remote_path"] or row["ingestion_id"])
        group_id = deterministic_group_id(source, "isolated_recording", stable_value)
        method = "isolated"
        missing = [
            name for name, value in (("caller", phone), ("agent", agent), ("timestamp", start))
            if not value
        ]
        reason = "Recording isolated because fallback metadata is missing: " + ", ".join(missing)

    conversation_date = start.date().isoformat() if start else None
    conn.execute(
        """INSERT INTO CallGroups
           (call_group_id, source, source_conversation_id, source_identifier_type,
            grouping_method, grouping_reason, normalized_caller_phone,
            normalized_agent_id, conversation_date, first_segment_started_at,
            last_segment_ended_at, latest_segment_received_at,
            expected_segment_count, group_status, ready_after, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'accumulating',?,?,?)
           ON CONFLICT(call_group_id) DO UPDATE SET
            first_segment_started_at=CASE
              WHEN excluded.first_segment_started_at < CallGroups.first_segment_started_at
                OR CallGroups.first_segment_started_at IS NULL
              THEN excluded.first_segment_started_at ELSE CallGroups.first_segment_started_at END,
            last_segment_ended_at=CASE
              WHEN excluded.last_segment_ended_at > CallGroups.last_segment_ended_at
                OR CallGroups.last_segment_ended_at IS NULL
              THEN excluded.last_segment_ended_at ELSE CallGroups.last_segment_ended_at END,
            latest_segment_received_at=excluded.latest_segment_received_at,
            expected_segment_count=COALESCE(excluded.expected_segment_count, CallGroups.expected_segment_count),
            group_status='accumulating', ready_after=excluded.ready_after,
            grouping_reason=excluded.grouping_reason, updated_at=excluded.updated_at""",
        (group_id, source, reliable_value, reliable_type, method, reason, phone, agent,
         conversation_date, start.isoformat() if start else None,
         end.isoformat() if end else None, now, expected, quiet_until, now, now),
    )
    conn.execute(
        "INSERT INTO CallGroupRecordings(call_group_id, ingestion_id, created_at) VALUES (?,?,?)",
        (group_id, row["ingestion_id"], now),
    )
    conn.execute(
        """UPDATE IngestedRecordings SET call_group_id=?, call_ended_at=?,
           normalized_caller_phone=?, normalized_agent_id=?, updated_at=?
           WHERE ingestion_id=?""",
        (group_id, end.isoformat() if end else None, phone, agent, now, row["ingestion_id"]),
    )
    conn.commit()
    log.info("call_group_id=%s recording_id=%s reason=%s", group_id, row["record_id"], reason)
    return group_id, reason


def store_segment_transcript(conn, ingestion_id: int, transcript: str,
                             transcription_result=None) -> None:
    provider = getattr(transcription_result, "provider", None)
    model = getattr(transcription_result, "model", None)
    language = getattr(transcription_result, "language", None)
    confidence = getattr(transcription_result, "confidence", None)
    fallback_used = bool(getattr(transcription_result, "fallback_used", False))
=======

# get the max attempts constant
from config import GRADING_MAX_ATTEMPTS

log = logging.getLogger(__name__)

RELIABLE_IDENTIFIERS = (
    ("linkedid", "source_linkedid"),
    ("interaction_id", "source_interaction_id"),
    ("session_id", "source_session_id"),
    ("conversation_id", "source_conversation_id"),
)


def normalize_phone(value: str | None) -> str | None:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) >= 7 else None


def normalize_agent(value: str | int | None) -> str | None:
    normalized = re.sub(r"[^a-z0-9]", "", str(value or "").casefold())
    return normalized or None


def parse_timestamp(value: str | datetime | None) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def deterministic_group_id(source: str, identifier_type: str, value: str) -> str:
    digest = hashlib.sha256(
        f"{source}\x1f{identifier_type}\x1f{value}".encode("utf-8")
    ).hexdigest()[:32]
    return f"cg-{digest}"


def _recording_end(start: datetime | None, metadata: dict) -> datetime | None:
    explicit = parse_timestamp(metadata.get("call_ended_at"))
    if explicit:
        return explicit
    try:
        duration = max(0, int(metadata.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    return start + timedelta(seconds=duration) if start else None


def assign_recording_to_group(conn, row, metadata: dict) -> tuple[str, str]:
    """Assign one persisted recording exactly once and return group ID/reason."""
    existing = conn.execute(
        "SELECT call_group_id FROM CallGroupRecordings WHERE ingestion_id=?",
        (row["ingestion_id"],),
    ).fetchone()
    if existing:
        return existing["call_group_id"], "Recording already belongs to this group."

    source = str(row["source"])
    start = parse_timestamp(metadata.get("call_started_at") or row["call_started_at"])
    end = _recording_end(start, metadata)
    phone = normalize_phone(metadata.get("lead_phone") or row["lead_phone"])
    agent = normalize_agent(
        metadata.get("agent_id") or metadata.get("agent_username") or row["agent_username"]
    )
    reliable_type = reliable_value = None
    for identifier_type, column in RELIABLE_IDENTIFIERS:
        value = metadata.get(identifier_type) or row[column]
        if value not in (None, ""):
            reliable_type, reliable_value = identifier_type, str(value).strip()
            break

    now = utc_now()
    expected = metadata.get("total_segments")
    try:
        expected = int(expected) if expected else None
    except (TypeError, ValueError):
        expected = None
    # Browser uploads are complete, known inputs. A standalone upload can be
    # graded immediately, while an explicitly segmented upload becomes ready
    # as soon as its expected member count is present. Discovery sources retain
    # the quiet window because another call leg may still arrive later.
    quiet_minutes = 0 if source == "dashboard_upload" else CALL_GROUP_QUIET_MINUTES
    quiet_until = (
        datetime.now(timezone.utc) + timedelta(minutes=quiet_minutes)
    ).isoformat()

    if reliable_value:
        group_id = deterministic_group_id(source, reliable_type, reliable_value)
        method = "source_identifier"
        reason = f"Grouped by reliable source {reliable_type}."
    elif phone and agent and start and end:
        conversation_date = start.date().isoformat()
        cutoff_before = (start - timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        cutoff_after = (end + timedelta(minutes=CALL_GROUP_GAP_MINUTES)).isoformat()
        match = conn.execute(
            """SELECT call_group_id FROM CallGroups
               WHERE source=? AND grouping_method='fallback'
                 AND normalized_caller_phone=? AND normalized_agent_id=?
                 AND conversation_date=?
                 AND last_segment_ended_at >= ?
                 AND first_segment_started_at <= ?
               ORDER BY last_segment_ended_at DESC LIMIT 1""",
            (source, phone, agent, conversation_date, cutoff_before, cutoff_after),
        ).fetchone()
        group_id = match["call_group_id"] if match else f"cg-{uuid.uuid4().hex}"
        method = "fallback"
        reason = (
            "Grouped by normalized caller, agent, date, and configured time gap."
            if match else
            "Started fallback group; no matching caller/agent/date/time group existed."
        )
    else:
        stable_value = str(row["record_id"] or row["remote_path"] or row["ingestion_id"])
        group_id = deterministic_group_id(source, "isolated_recording", stable_value)
        method = "isolated"
        missing = [
            name for name, value in (("caller", phone), ("agent", agent), ("timestamp", start))
            if not value
        ]
        reason = "Recording isolated because fallback metadata is missing: " + ", ".join(missing)

    conversation_date = start.date().isoformat() if start else None
    conn.execute(
        """INSERT INTO CallGroups
           (call_group_id, source, source_conversation_id, source_identifier_type,
            grouping_method, grouping_reason, normalized_caller_phone,
            normalized_agent_id, conversation_date, first_segment_started_at,
            last_segment_ended_at, latest_segment_received_at,
            expected_segment_count, group_status, ready_after, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'accumulating',?,?,?)
           ON CONFLICT(call_group_id) DO UPDATE SET
            first_segment_started_at=CASE
              WHEN excluded.first_segment_started_at < CallGroups.first_segment_started_at
                OR CallGroups.first_segment_started_at IS NULL
              THEN excluded.first_segment_started_at ELSE CallGroups.first_segment_started_at END,
            last_segment_ended_at=CASE
              WHEN excluded.last_segment_ended_at > CallGroups.last_segment_ended_at
                OR CallGroups.last_segment_ended_at IS NULL
              THEN excluded.last_segment_ended_at ELSE CallGroups.last_segment_ended_at END,
            latest_segment_received_at=excluded.latest_segment_received_at,
            expected_segment_count=COALESCE(excluded.expected_segment_count, CallGroups.expected_segment_count),
            group_status='accumulating', ready_after=excluded.ready_after,
            grouping_reason=excluded.grouping_reason, updated_at=excluded.updated_at""",
        (group_id, source, reliable_value, reliable_type, method, reason, phone, agent,
         conversation_date, start.isoformat() if start else None,
         end.isoformat() if end else None, now, expected, quiet_until, now, now),
    )
    conn.execute(
        "INSERT INTO CallGroupRecordings(call_group_id, ingestion_id, created_at) VALUES (?,?,?)",
        (group_id, row["ingestion_id"], now),
    )
    conn.execute(
        """UPDATE IngestedRecordings SET call_group_id=?, call_ended_at=?,
           normalized_caller_phone=?, normalized_agent_id=?, updated_at=?
           WHERE ingestion_id=?""",
        (group_id, end.isoformat() if end else None, phone, agent, now, row["ingestion_id"]),
    )
    conn.commit()
    log.info("call_group_id=%s recording_id=%s reason=%s", group_id, row["record_id"], reason)
    return group_id, reason


def store_segment_transcript(conn, ingestion_id: int, transcript: str,
                             transcription_result=None) -> None:
    provider = getattr(transcription_result, "provider", None)
    model = getattr(transcription_result, "model", None)
    language = getattr(transcription_result, "language", None)
    confidence = getattr(transcription_result, "confidence", None)
    fallback_used = bool(getattr(transcription_result, "fallback_used", False))
    request_id = getattr(transcription_result, "request_id", None)
    zero_data_retention = getattr(transcription_result, "zero_data_retention", None)
>>>>>>> ae3a2fc (more code cleanups)
    raw_segments = (
        transcription_result.segments_as_dicts()
        if transcription_result is not None else []
    )
    segments = canonicalize_segments(raw_segments)
    log.info("transcript_segments ingestion_id=%s returned=%d stored_nonempty=%d",
             ingestion_id, len(raw_segments), len(segments))
    conn.execute(
        """UPDATE IngestedRecordings SET transcription_text=?,
           transcription_status='completed', transcribed_at=?,
           transcription_provider=?, transcription_model=?,
           transcription_segments_json=?, transcription_language=?,
           transcription_fallback_used=?, transcription_confidence=?, updated_at=?
           WHERE ingestion_id=?""",
        (transcript, utc_now(), provider, model, json.dumps(segments), language,
         int(fallback_used), confidence, utc_now(), ingestion_id),
    )
    conn.commit()


def _clock(seconds) -> str:
    try:
        total = max(0, round(float(seconds or 0)))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _timestamped_transcript(row, offset_seconds: float) -> tuple[str, float]:
    """Render stored Whisper segments in readable 30-second evidence windows."""
    try:
        segments = json.loads(row["transcription_segments_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        segments = []
    usable = canonicalize_segments(segments)
    if not usable:
        return row["transcription_text"] or "", 0

    lines, words = [], []
    window_start = None
    active_speaker = None
    maximum_end = 0.0

    def flush():
        if words:
            speaker = f"{active_speaker}: " if active_speaker else ""
            lines.append(f"[{_clock(offset_seconds + (window_start or 0))}] {speaker}{' '.join(words)}")

    for item in usable:
        try:
            start = max(0.0, float(item.get("start_seconds") or 0))
            end = max(start, float(item.get("end_seconds") or start))
        except (TypeError, ValueError):
            start, end = 0.0, 0.0
        maximum_end = max(maximum_end, end)
        speaker = str(item.get("speaker_label") or "Unknown speaker").strip()
<<<<<<< HEAD
        if words and (speaker != active_speaker or start - (window_start or 0) >= 30):
            flush()
            words = []
            window_start = None
        if window_start is None:
            window_start = start
            active_speaker = speaker
        words.append(str(item["text"]).strip())
    flush()
    return "\n".join(lines), maximum_end


def claim_ready_groups(conn, limit: int) -> list:
    now = utc_now()

    if conn.backend == "postgres":
        conn.execute("BEGIN")
        lock = " FOR UPDATE SKIP LOCKED"
    else:
        conn.execute("BEGIN IMMEDIATE")
        lock = ""

    rows = conn.execute(
        """
        SELECT g.*
        FROM CallGroups g
        WHERE g.group_status IN ('accumulating', 'grade_failed')
          AND (
                (
                    g.expected_segment_count IS NOT NULL
                    AND g.expected_segment_count > 0
                    AND g.expected_segment_count <= (
                        SELECT COUNT(*)
                        FROM CallGroupRecordings m
                        WHERE m.call_group_id = g.call_group_id
                    )
                    AND NOT EXISTS (
                        SELECT 1
                        FROM CallGroupRecordings m
                        JOIN IngestedRecordings r
                          ON r.ingestion_id = m.ingestion_id
                        WHERE m.call_group_id = g.call_group_id
                          AND COALESCE(r.transcription_status, '') <> 'completed'
                    )
                )
                OR
                (
                    g.expected_segment_count IS NULL
                    AND g.ready_after <= ?
                    AND NOT EXISTS (
                        SELECT 1
                        FROM CallGroupRecordings m
                        JOIN IngestedRecordings r
                          ON r.ingestion_id = m.ingestion_id
                        WHERE m.call_group_id = g.call_group_id
                          AND COALESCE(r.transcription_status, '') <> 'completed'
                    )
                )
          )
        ORDER BY g.ready_after
        LIMIT ?
        """ + lock,
        (now, limit),
    ).fetchall()

    for row in rows:
        conn.execute(
            """
            UPDATE CallGroups
            SET group_status='grading',
                updated_at=?
            WHERE call_group_id=?
            """,
            (now, row["call_group_id"]),
        )

    conn.commit()
    return rows


def recover_stale_grading(conn, stale_minutes: int) -> int:
    """Return grading leases abandoned by an interrupted worker to retry state."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat()
    cursor = conn.execute(
        """UPDATE CallGroups SET group_status='grade_failed',
           last_error='Grading lease expired; returned to queue', updated_at=?
           WHERE group_status='grading' AND updated_at < ?""",
        (utc_now(), cutoff),
    )
    conn.commit()
    return cursor.rowcount


def combined_group_transcript(conn, call_group_id: str) -> tuple[str, list, dict]:
    rows = conn.execute(
        """SELECT r.*, m.segment_order FROM CallGroupRecordings m
           JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id
           WHERE m.call_group_id=?
           ORDER BY CASE WHEN r.segment_number IS NULL THEN 1 ELSE 0 END,
                    r.segment_number,
                    CASE WHEN r.call_started_at IS NULL THEN 1 ELSE 0 END,
                    r.call_started_at, r.ingestion_id""",
        (call_group_id,),
    ).fetchall()
    sections = []
    combined_segments = []
    recording_offset = 0.0
    for index, row in enumerate(rows, 1):
        recording_id = row["record_id"] or row["ingestion_id"]
        segment_number = row["segment_number"] or index
        rendered, segment_duration = _timestamped_transcript(row, recording_offset)
        try:
            stored_segments = json.loads(row["transcription_segments_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            stored_segments = []
=======
        if words and (speaker != active_speaker or start - (window_start or 0) >= 30):
            flush()
            words = []
            window_start = None
        if window_start is None:
            window_start = start
            active_speaker = speaker
        words.append(str(item["text"]).strip())
    flush()
    return "\n".join(lines), maximum_end


def claim_ready_groups(conn, limit: int) -> list:
    now = utc_now()

    if conn.backend == "postgres":
        conn.execute("BEGIN")
        lock = " FOR UPDATE SKIP LOCKED"
    else:
        conn.execute("BEGIN IMMEDIATE")
        lock = ""

    rows = conn.execute(
        """
        SELECT g.*
        FROM CallGroups g
        WHERE g.group_status IN ('accumulating', 'grade_failed')
          AND g.grading_attempts < ?
          AND (
                (
                    g.expected_segment_count IS NOT NULL
                    AND g.expected_segment_count > 0
                    AND g.expected_segment_count <= (
                        SELECT COUNT(*)
                        FROM CallGroupRecordings m
                        WHERE m.call_group_id = g.call_group_id
                    )
                    AND NOT EXISTS (
                        SELECT 1
                        FROM CallGroupRecordings m
                        JOIN IngestedRecordings r
                          ON r.ingestion_id = m.ingestion_id
                        WHERE m.call_group_id = g.call_group_id
                         AND COALESCE(transcription_status, '')
                            NOT IN ('completed', 'permanent_failed')
                        )
                )
                OR
                (
                    g.expected_segment_count IS NULL
                    AND g.ready_after <= ?
                    AND NOT EXISTS (
                        SELECT 1
                        FROM CallGroupRecordings m
                        JOIN IngestedRecordings r
                          ON r.ingestion_id = m.ingestion_id
                        WHERE m.call_group_id = g.call_group_id
                          AND COALESCE(
                              r.transcription_status,
                              ''
                          ) <> 'completed'
                    )
                )
          )
        ORDER BY g.ready_after
        LIMIT ?
        """ + lock,
        (
            GRADING_MAX_ATTEMPTS,
            now,
            limit,
        ),
    ).fetchall()

    for row in rows:
        conn.execute(
            """
            UPDATE CallGroups
            SET group_status='grading',
                grading_attempts=grading_attempts+1,
                updated_at=?
            WHERE call_group_id=?
            """,
            (
                now,
                row["call_group_id"],
            ),
        )

    conn.commit()

    return rows


def combined_group_transcript(conn, call_group_id: str) -> tuple[str, list, dict]:
    rows = conn.execute(
        """SELECT r.*, m.segment_order FROM CallGroupRecordings m
           JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id
           WHERE m.call_group_id=?
           ORDER BY CASE WHEN r.segment_number IS NULL THEN 1 ELSE 0 END,
                    r.segment_number,
                    CASE WHEN r.call_started_at IS NULL THEN 1 ELSE 0 END,
                    r.call_started_at, r.ingestion_id""",
        (call_group_id,),
    ).fetchall()
    sections = []
    combined_segments = []
    recording_offset = 0.0
    for index, row in enumerate(rows, 1):
        recording_id = row["record_id"] or row["ingestion_id"]
        segment_number = row["segment_number"] or index
        rendered, segment_duration = _timestamped_transcript(row, recording_offset)
        try:
            stored_segments = json.loads(row["transcription_segments_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            stored_segments = []
>>>>>>> ae3a2fc (more code cleanups)
        canonical_stored = canonicalize_segments(stored_segments)
        for stored in canonical_stored:
            try:
                start = recording_offset + float(stored.get("start_seconds") or 0)
<<<<<<< HEAD
                end = recording_offset + float(stored.get("end_seconds") or stored.get("start_seconds") or 0)
            except (TypeError, ValueError):
                continue
            combined_segments.append({
                "ingestion_id": row["ingestion_id"], "recording_id": recording_id,
                "start": start, "end": max(start, end),
                "recording_start_seconds": float(stored.get("start_seconds") or 0),
                "text": str(stored.get("text") or "").strip(),
                "speaker": stored.get("speaker_label") or "Unknown speaker",
                "speaker_id": stored.get("speaker_id"),
                "speaker_role": stored.get("speaker_role"),
                "speaker_label": stored.get("speaker_label"),
                "confidence": stored.get("confidence"),
                "words": stored.get("words") if isinstance(stored.get("words"), list) else [],
            })
        sections.append(
            f"--- Segment {segment_number} | recording_id={recording_id} | "
            f"agent={row['agent_username'] or 'unknown'} | "
            f"started={row['call_started_at'] or 'unknown'} ---\n"
            f"{rendered}"
        )
        conn.execute(
            "UPDATE CallGroupRecordings SET segment_order=? WHERE ingestion_id=?",
            (index, row["ingestion_id"]),
        )
        recording_offset += segment_duration
    def row_duration(row) -> int:
        started = parse_timestamp(row["call_started_at"])
        ended = parse_timestamp(row["call_ended_at"])
        if started and ended:
            return max(0, round((ended - started).total_seconds()))
        try:
            return max(0, int(json.loads(row["metadata_json"] or "{}").get("duration") or 0))
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0

    def row_metadata(row) -> dict:
        try:
            value = json.loads(row["metadata_json"] or "{}")
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}

    final_segment_metadata = row_metadata(rows[-1]) if rows else {}
    agent_usernames = list(dict.fromkeys(
        str(row["agent_username"]).strip()
        for row in rows if row["agent_username"]
    ))
    transfer_destinations = list(dict.fromkeys(
        str(value).strip() for row in rows
        for value in (row_metadata(row).get("transfer_ext"),)
        if value not in (None, "")
    ))
    transfer_received = any(bool(row_metadata(row).get("transfer_received")) for row in rows)
    is_transfer = len(rows) > 1 or len(agent_usernames) > 1 or bool(transfer_destinations) or transfer_received
    # A platform-confirmed inbound transfer is not automatically a two-agent handoff.
    two_agent_conversation = len(rows) > 1 or len(agent_usernames) > 1
    metadata = {
        "call_group_id": call_group_id,
        "uuid": call_group_id,
=======
                end = recording_offset + float(
                    stored.get("end_seconds")
                    or stored.get("start_seconds")
                    or 0
                )
            except (TypeError, ValueError):
                valid_segment = False
            else:
                valid_segment = True

            if valid_segment:
                combined_segments.append({
                    "ingestion_id": row["ingestion_id"],
                    "recording_id": recording_id,
                    "start": start,
                    "end": max(start, end),
                    "recording_start_seconds": float(
                        stored.get("start_seconds") or 0
                    ),
                    "text": str(stored.get("text") or "").strip(),
                    "speaker": stored.get("speaker_label") or "Unknown speaker",
                    "speaker_id": stored.get("speaker_id"),
                    "speaker_role": stored.get("speaker_role"),
                    "speaker_label": stored.get("speaker_label"),
                    "confidence": stored.get("confidence"),
                    "words": (
                        stored.get("words")
                        if isinstance(stored.get("words"), list)
                        else []
                    ),
                })
        sections.append(
            f"--- Segment {segment_number} | recording_id={recording_id} | "
            f"agent={row['agent_username'] or 'unknown'} | "
            f"started={row['call_started_at'] or 'unknown'} ---\n"
            f"{rendered}"
        )
        conn.execute(
            "UPDATE CallGroupRecordings SET segment_order=? WHERE ingestion_id=?",
            (index, row["ingestion_id"]),
        )
        recording_offset += segment_duration
    def row_duration(row) -> int:
        started = parse_timestamp(row["call_started_at"])
        ended = parse_timestamp(row["call_ended_at"])
        if started and ended:
            return max(0, round((ended - started).total_seconds()))
        try:
            return max(0, int(json.loads(row["metadata_json"] or "{}").get("duration") or 0))
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0

    def row_metadata(row) -> dict:
        try:
            value = json.loads(row["metadata_json"] or "{}")
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}

    final_segment_metadata = row_metadata(rows[-1]) if rows else {}
    agent_usernames = list(dict.fromkeys(
        str(row["agent_username"]).strip()
        for row in rows if row["agent_username"]
    ))
    transfer_destinations = list(dict.fromkeys(
        str(value).strip() for row in rows
        for value in (row_metadata(row).get("transfer_ext"),)
        if value not in (None, "")
    ))
    transfer_received = any(bool(row_metadata(row).get("transfer_received")) for row in rows)
    is_transfer = len(rows) > 1 or len(agent_usernames) > 1 or bool(transfer_destinations) or transfer_received
    # A platform-confirmed inbound transfer is not automatically a two-agent handoff.
    two_agent_conversation = len(agent_usernames) > 1
    metadata = {
        "call_group_id": call_group_id,
        "uuid": call_group_id,
>>>>>>> ae3a2fc (more code cleanups)
        "agent_username": next((r["agent_username"] for r in rows if r["agent_username"]), None),
        "metadata_agent_name": next(
            (row_metadata(row).get("metadata_agent_name") for row in rows
             if row_metadata(row).get("metadata_agent_name")), None,
        ),
        "agent_name": next(
            (row_metadata(row).get("agent_name") or row_metadata(row).get("metadata_agent_name")
             for row in rows
             if row_metadata(row).get("agent_name") or row_metadata(row).get("metadata_agent_name")),
            None,
        ),
        "agent_correlation_status": next(
            (row_metadata(row).get("agent_correlation_status") for row in rows
             if row_metadata(row).get("agent_correlation_status")), "PENDING",
        ),
        "agent_correlation_method": next(
            (row_metadata(row).get("agent_correlation_method") for row in rows
             if row_metadata(row).get("agent_correlation_method")), None,
        ),
        "agent_correlation_reason": next(
            (row_metadata(row).get("agent_correlation_reason") for row in rows
             if row_metadata(row).get("agent_correlation_reason")),
            "awaiting_source_metadata",
        ),
        "lead_phone": next((r["lead_phone"] for r in rows if r["lead_phone"]), None),
        "call_date": next(((r["call_started_at"] or "")[:10] for r in rows if r["call_started_at"]), None),
        "duration": sum(row_duration(row) for row in rows),
        "recording_ids": [r["record_id"] or str(r["ingestion_id"]) for r in rows],
        "recording_id": rows[0]["record_id"] if rows else None,
        "recording_segment_count": len(rows),
        "transcript_status": "completed" if rows and all(
            r["transcription_status"] == "completed" for r in rows
        ) else "incomplete",
        "transcript_length": len("\n\n".join(sections)),
        "transcription_model": next((r["transcription_model"] for r in rows if r["transcription_model"]), None),
        "transcription_provider": next((r["transcription_provider"] for r in rows if r["transcription_provider"]), None),
        "timestamp_segments": combined_segments,
        "transcript_segment_text_missing": any(
            bool(json.loads(r["transcription_segments_json"] or "[]"))
            and not canonicalize_segments(json.loads(r["transcription_segments_json"] or "[]"))
            for r in rows
        ),
        "timestamp_source": "stored_whisper_segments",
        "agent_usernames": agent_usernames,
        "is_transfer": is_transfer,
        "two_agent_conversation": two_agent_conversation,
        "transfer_context": (
            "This is a transferred call. Two agents may speak to each other during "
            "the handoff; do not treat agent-to-agent statements as customer answers."
            if two_agent_conversation else (
                "The dialer confirmed that the agent received this inbound transfer."
                if transfer_received else None
            )
        ),
        "transfer_ext": (
            transfer_destinations[-1] if transfer_destinations else
            ("Transferred call; two agents speaking during handoff" if is_transfer else None)
        ),
        "source_program": next(
            (row_metadata(row).get("source_program") for row in rows
             if row_metadata(row).get("source_program")), None,
        ),
        "call_direction": final_segment_metadata.get("call_direction"),
        "inbound_call": bool(final_segment_metadata.get("inbound_call")),
        "inbound_answered": bool(final_segment_metadata.get("inbound_answered")),
        "transfer_received": transfer_received,
        "transfer_evidence": final_segment_metadata.get("transfer_evidence"),
    }
    for key in (
        "source_dialer", "vicidial_system", "dialer_source", "source_color",
        "user_group", "team",
        "database_program", "program", "campaign", "campaign_id", "list_id",
        "transfer_status", "disposition",
        "audio_format", "audio_duration_seconds", "audio_validation_status",
        "transcript_word_count",
        "script_name", "recording_source", "filename_loan_hint", "loan_hint_reliable",
    ):
        value = next(
            (row_metadata(row).get(key) for row in rows
             if row_metadata(row).get(key) not in (None, "")), None,
        )
        if value not in (None, ""):
            metadata[key] = value
    for key in (
        "hangup_disposition", "hangup_cause", "termination_reason",
        "call_status", "disconnected_by", "hangup_party", "hangup_source",
        "hangup", "recording_incomplete", "transcript_complete",
        "answered_status", "voicemail_detected", "audio_usable",
        "duplicate_recording",
    ):
        if final_segment_metadata.get(key) not in (None, ""):
            metadata[key] = final_segment_metadata[key]
    transcript = "\n\n".join(sections)
    conn.execute(
        "UPDATE CallGroups SET combined_transcript=?, updated_at=? WHERE call_group_id=?",
        (transcript, utc_now(), call_group_id),
    )
    conn.commit()
    return transcript, rows, metadata


def finish_group(conn, call_group_id: str, error: str | None = None) -> None:
    conn.execute(
        "UPDATE CallGroups SET group_status=?, last_error=?, updated_at=? WHERE call_group_id=?",
        ("grade_failed" if error else "completed", error, utc_now(), call_group_id),
    )
    conn.execute(
        """UPDATE IngestedRecordings SET status=?, last_error=?, updated_at=?
           WHERE ingestion_id IN (
               SELECT ingestion_id FROM CallGroupRecordings WHERE call_group_id=?
           )""",
        ("failed" if error else "completed", error, utc_now(), call_group_id),
    )
    conn.commit()
