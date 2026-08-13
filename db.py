"""Database access supporting SQLite for tests and PostgreSQL for production."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import config

DB_PATH = config.DB_PATH  # compatibility for tests and local overrides

#modifed the group to accept multiple segmented files
_INGESTION_GROUP_COLUMNS = {

    "source_linkedid": "TEXT",
    "source_interaction_id": "TEXT",
    "source_session_id": "TEXT",
    "source_conversation_id": "TEXT",
    "source_uniqueid": "TEXT",

    #multipart recording / filename-parser metadata
    "parent_call_id": "TEXT",
    "segment_number": "INTEGER",
    "total_segments": "INTEGER",
    "recording_scope": "TEXT",

    "call_group_id": "TEXT",
    "call_ended_at": "TEXT",
    "normalized_caller_phone": "TEXT",
    "normalized_agent_id": "TEXT",
    "transcription_text": "TEXT",
    "transcription_status": "TEXT",
    "transcribed_at": "TEXT",
    "transcription_provider": "TEXT",
    "transcription_model": "TEXT",
    "transcription_segments_json": "TEXT",
    "transcription_language": "TEXT",
    "transcription_fallback_used": "INTEGER NOT NULL DEFAULT 0",
    "transcription_confidence": "REAL",
    "next_attempt_at": "TEXT",
}


_NON_IDR_HANGUP_COLUMNS = {
    "call_end_reason": "TEXT", "hangup_detected": "INTEGER NOT NULL DEFAULT 0",
    "hangup_party": "TEXT", "hangup_confidence": "REAL",
    "hangup_evidence": "TEXT NOT NULL DEFAULT '[]'",
    "last_completed_script_step": "TEXT", "call_duration_seconds": "INTEGER",
    "agent_termination_flag": "TEXT",
    "hangup_manual_override": "INTEGER NOT NULL DEFAULT 0",
    "hangup_override_reason": "TEXT", "hangup_reviewed_by": "TEXT",
    "hangup_reviewed_at": "TEXT",
}

_NON_IDR_OUTCOME_COLUMNS = {
    "qa_outcome": "TEXT", "non_gradable_reason": "TEXT",
    "gradable": "INTEGER NOT NULL DEFAULT 0", "termination_stage": "TEXT",
    "termination_confidence": "REAL", "termination_evidence": "TEXT NOT NULL DEFAULT '[]'",
    "duration_seconds": "INTEGER", "excluded_from_agent_score": "INTEGER NOT NULL DEFAULT 1",
    "manual_review_required": "INTEGER NOT NULL DEFAULT 0",
    "outcome_manual_override": "INTEGER NOT NULL DEFAULT 0",
    "outcome_override_reason": "TEXT", "outcome_reviewed_by": "TEXT",
    "outcome_reviewed_at": "TEXT",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class HybridRow:
    """A database row addressable by column name or numeric position."""

    def __init__(self, names, values):
        self._names = tuple(names)
        self._values = tuple(values)
        self._mapping = dict(zip(self._names, self._values))

    def __getitem__(self, key):
        return self._values[key] if isinstance(key, int) else self._mapping[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return self._mapping.keys()

    def as_dict(self):
        return dict(self._mapping)


def _postgres_row_factory(cursor):
    # DDL and UPDATE statements have no result description. Psycopg still
    # asks for a row maker, although it will not use it when no rows exist.
    names = [column.name for column in (cursor.description or ())]
    return lambda values: HybridRow(names, values)


class DatabaseConnection:
    def __init__(self, raw, backend: str):
        self.raw = raw
        self.backend = backend

    def execute(self, sql: str, params=()):
        if self.backend == "postgres":
            sql = sql.replace("?", "%s")
            cursor = self.raw.cursor()
            cursor.execute(sql, params)
            return cursor
        return self.raw.execute(sql, params)

    def executescript(self, sql: str):
        if self.backend == "postgres":
            cursor = self.raw.cursor()
            cursor.execute(sql)
            return cursor
        return self.raw.executescript(sql)

    def cursor(self):
        """Expose the standard DB-API cursor expected by pandas and legacy code."""
        return self.raw.cursor()

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def get_connection() -> DatabaseConnection:
    url = os.getenv("DATABASE_URL") or config.DATABASE_URL
    if url.startswith(("postgresql://", "postgres://")):
        import psycopg

        raw = psycopg.connect(url, row_factory=_postgres_row_factory)
        return DatabaseConnection(raw, "postgres")

    raw = sqlite3.connect(DB_PATH, timeout=5)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys=ON")
    raw.execute("PRAGMA busy_timeout=5000")
    raw.execute("PRAGMA journal_mode=WAL")
    return DatabaseConnection(raw, "sqlite")


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS Agents (
    agent_id INTEGER PRIMARY KEY, full_name TEXT, department TEXT
);
CREATE TABLE IF NOT EXISTS CallEvaluations (
    evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_uuid TEXT UNIQUE, call_group_id TEXT UNIQUE, agent_name TEXT, agent_id INTEGER,
    lead_phone TEXT, call_date TEXT,
    call_timestamp TEXT DEFAULT (datetime('now')),
    duration_seconds INTEGER, hangup_source TEXT, transfer_destination TEXT,
    detected_loan_type TEXT, category TEXT, transcription_text TEXT,
    qa_score INTEGER, qa_feedback TEXT, qa_summary TEXT, grading_json TEXT,
    conversion_status TEXT NOT NULL DEFAULT 'unknown', empathy_score INTEGER,
    review_status TEXT NOT NULL DEFAULT 'pending', reviewed_by TEXT,
    reviewed_at TEXT, rubric_version TEXT, model_name TEXT,
    calibration_program TEXT, overall_status TEXT, pass_rate_credit INTEGER
);
CREATE TABLE IF NOT EXISTS EvaluationReviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER NOT NULL, reviewer TEXT NOT NULL, action TEXT NOT NULL,
    previous_score INTEGER, new_score INTEGER, notes TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (evaluation_id) REFERENCES CallEvaluations(evaluation_id)
);
CREATE TABLE IF NOT EXISTS IngestedRecordings (
    ingestion_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL, remote_path TEXT NOT NULL, filename TEXT NOT NULL,
    source_call_id TEXT, record_id TEXT, agent_username TEXT,
    source_linkedid TEXT, source_interaction_id TEXT, source_session_id TEXT,
    source_uniqueid TEXT, source_conversation_id TEXT, call_group_id TEXT, call_ended_at TEXT,
    parent_call_id TEXT, segment_number INTEGER, total_segments INTEGER,
    normalized_caller_phone TEXT, normalized_agent_id TEXT,
    transcription_text TEXT, transcription_status TEXT,
    transcribed_at TEXT, transcription_provider TEXT, transcription_model TEXT,
    transcription_segments_json TEXT, transcription_language TEXT,
    transcription_fallback_used INTEGER NOT NULL DEFAULT 0,
    transcription_confidence REAL, next_attempt_at TEXT,
    loan_type_hint TEXT, call_started_at TEXT, lead_phone TEXT,
    remote_size INTEGER NOT NULL, remote_modified_at INTEGER NOT NULL,
    stable_observations INTEGER NOT NULL DEFAULT 1,
    checksum_sha256 TEXT, local_path TEXT,
    status TEXT NOT NULL DEFAULT 'discovered', attempts INTEGER NOT NULL DEFAULT 0,
    download_attempts INTEGER NOT NULL DEFAULT 0,
    processing_attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT, metadata_json TEXT NOT NULL DEFAULT '{}',
    discovered_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(source, remote_path)
);
CREATE TABLE IF NOT EXISTS CallGroups (
    call_group_id TEXT PRIMARY KEY, source TEXT NOT NULL,
    source_conversation_id TEXT, source_identifier_type TEXT,
    grouping_method TEXT NOT NULL, grouping_reason TEXT NOT NULL,
    normalized_caller_phone TEXT, normalized_agent_id TEXT,
    conversation_date TEXT, first_segment_started_at TEXT,
    last_segment_ended_at TEXT, latest_segment_received_at TEXT NOT NULL,
    expected_segment_count INTEGER, group_status TEXT NOT NULL DEFAULT 'accumulating',
    ready_after TEXT NOT NULL, combined_transcript TEXT,
    last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS CallGroupRecordings (
    call_group_id TEXT NOT NULL, ingestion_id BIGINT NOT NULL UNIQUE,
    segment_order INTEGER, created_at TEXT NOT NULL,
    PRIMARY KEY (call_group_id, ingestion_id),
    FOREIGN KEY (call_group_id) REFERENCES CallGroups(call_group_id),
    FOREIGN KEY (ingestion_id) REFERENCES IngestedRecordings(ingestion_id)
);
CREATE TABLE IF NOT EXISTS NonIDRScriptEvaluations (
    non_idr_evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id BIGINT NOT NULL, call_group_id TEXT NOT NULL UNIQUE,
    detected_program TEXT NOT NULL, primary_program TEXT NOT NULL,
    program_confidence REAL NOT NULL, classification_status TEXT NOT NULL,
    classification_method TEXT NOT NULL, classification_evidence TEXT NOT NULL,
    transition_detected INTEGER NOT NULL DEFAULT 0, script_version TEXT,
    shadow_score INTEGER, official_score INTEGER,
    criteria_json TEXT NOT NULL DEFAULT '[]', manual_override INTEGER NOT NULL DEFAULT 0,
    override_reason TEXT, reviewed_by TEXT, reviewed_at TEXT,
    call_end_reason TEXT, hangup_detected INTEGER NOT NULL DEFAULT 0,
    hangup_party TEXT, hangup_confidence REAL,
    hangup_evidence TEXT NOT NULL DEFAULT '[]', last_completed_script_step TEXT,
    call_duration_seconds INTEGER, agent_termination_flag TEXT,
    hangup_manual_override INTEGER NOT NULL DEFAULT 0,
    hangup_override_reason TEXT, hangup_reviewed_by TEXT, hangup_reviewed_at TEXT,
    qa_outcome TEXT, non_gradable_reason TEXT, gradable INTEGER NOT NULL DEFAULT 0,
    termination_stage TEXT, termination_confidence REAL,
    termination_evidence TEXT NOT NULL DEFAULT '[]', duration_seconds INTEGER,
    excluded_from_agent_score INTEGER NOT NULL DEFAULT 1,
    manual_review_required INTEGER NOT NULL DEFAULT 0,
    outcome_manual_override INTEGER NOT NULL DEFAULT 0,
    outcome_override_reason TEXT, outcome_reviewed_by TEXT, outcome_reviewed_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY (evaluation_id) REFERENCES CallEvaluations(evaluation_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_score ON CallEvaluations(agent_name, qa_score);
CREATE INDEX IF NOT EXISTS idx_call_date ON CallEvaluations(call_date);
CREATE INDEX IF NOT EXISTS idx_evaluation_timestamp ON CallEvaluations(call_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_evaluation_category ON CallEvaluations(category, call_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_ingestion_status ON IngestedRecordings(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_ingestion_source_call
    ON IngestedRecordings(source, source_call_id) WHERE source_call_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_ingestion_checksum
    ON IngestedRecordings(checksum_sha256) WHERE checksum_sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_group_ready ON CallGroups(group_status, ready_after);
CREATE INDEX IF NOT EXISTS idx_group_source_conversation
    ON CallGroups(source, source_identifier_type, source_conversation_id);
CREATE INDEX IF NOT EXISTS idx_group_membership ON CallGroupRecordings(call_group_id, segment_order);
CREATE INDEX IF NOT EXISTS idx_non_idr_status
    ON NonIDRScriptEvaluations(classification_status, primary_program);
"""

POSTGRES_SCHEMA = SQLITE_SCHEMA.replace(
    "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"
).replace("call_timestamp TEXT DEFAULT (datetime('now'))", "call_timestamp TEXT")


def init_db():
    conn = get_connection()
    try:
        conn.executescript(POSTGRES_SCHEMA if conn.backend == "postgres" else SQLITE_SCHEMA)
        if conn.backend == "sqlite":
            _migrate_sqlite(conn)
        else:
            conn.execute(
                """ALTER TABLE CallEvaluations
                   ADD COLUMN IF NOT EXISTS conversion_status TEXT NOT NULL DEFAULT 'unknown'"""
            )
            conn.execute(
                "ALTER TABLE CallEvaluations ADD COLUMN IF NOT EXISTS empathy_score INTEGER"
            )
            for name, definition in {
                "call_group_id": "TEXT",
                "calibration_program": "TEXT",
                "overall_status": "TEXT",
                "pass_rate_credit": "INTEGER",
            }.items():
                conn.execute(
                    f"ALTER TABLE CallEvaluations ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            for name, definition in _INGESTION_GROUP_COLUMNS.items():
                conn.execute(
                    f"ALTER TABLE IngestedRecordings ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            for name, definition in _NON_IDR_HANGUP_COLUMNS.items():
                conn.execute(
                    f"ALTER TABLE NonIDRScriptEvaluations ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            for name, definition in _NON_IDR_OUTCOME_COLUMNS.items():
                conn.execute(
                    f"ALTER TABLE NonIDRScriptEvaluations ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
        # Older releases made source_call_id unique. A shared conversation ID
        # must be allowed on every recording leg.
        conn.execute("DROP INDEX IF EXISTS idx_ingestion_source_call")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ingestion_source_call "
            "ON IngestedRecordings(source, source_call_id)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_evaluation_call_group "
            "ON CallEvaluations(call_group_id) WHERE call_group_id IS NOT NULL"
        )
        for sql in (
            "CREATE INDEX IF NOT EXISTS idx_ingestion_linkedid "
            "ON IngestedRecordings(source, source_linkedid)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_interaction "
            "ON IngestedRecordings(source, source_interaction_id)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_conversation "
            "ON IngestedRecordings(source, source_conversation_id)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_group "
            "ON IngestedRecordings(call_group_id)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_fallback_match "
            "ON IngestedRecordings(source, normalized_caller_phone, "
            "normalized_agent_id, call_started_at)",
        ):
            conn.execute(sql)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_evaluation_conversion "
            "ON CallEvaluations(conversion_status)"
        )
        conn.commit()
    finally:
        conn.close()


def _migrate_sqlite(conn):
    evaluation_columns = {row[1] for row in conn.execute("PRAGMA table_info(CallEvaluations)")}
    for name, definition in {
        "review_status": "TEXT NOT NULL DEFAULT 'pending'", "reviewed_by": "TEXT",
        "reviewed_at": "TEXT", "rubric_version": "TEXT", "model_name": "TEXT",
        "conversion_status": "TEXT NOT NULL DEFAULT 'unknown'",
        "empathy_score": "INTEGER",
        "call_group_id": "TEXT",
        "calibration_program": "TEXT",
        "overall_status": "TEXT",
        "pass_rate_credit": "INTEGER",
    }.items():
        if name not in evaluation_columns:
            conn.execute(f"ALTER TABLE CallEvaluations ADD COLUMN {name} {definition}")
    ingestion_columns = {row[1] for row in conn.execute("PRAGMA table_info(IngestedRecordings)")}
    definitions = {
        "download_attempts": "INTEGER NOT NULL DEFAULT 0",
        "processing_attempts": "INTEGER NOT NULL DEFAULT 0",
        **_INGESTION_GROUP_COLUMNS,
    }
    for name, definition in definitions.items():
        if name not in ingestion_columns:
            conn.execute(f"ALTER TABLE IngestedRecordings ADD COLUMN {name} {definition}")
    shadow_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(NonIDRScriptEvaluations)")
    }
    for name, definition in _NON_IDR_HANGUP_COLUMNS.items():
        if name not in shadow_columns:
            conn.execute(
                f"ALTER TABLE NonIDRScriptEvaluations ADD COLUMN {name} {definition}"
            )
    shadow_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(NonIDRScriptEvaluations)")
    }
    for name, definition in _NON_IDR_OUTCOME_COLUMNS.items():
        if name not in shadow_columns:
            conn.execute(
                f"ALTER TABLE NonIDRScriptEvaluations ADD COLUMN {name} {definition}"
            )
# changed to track and up date the database state of a remote recording file during the ingestion process
def observe_remote_recording(
    conn: Any,
    *,
    source: str,
    remote_path: str,
    filename: str,
    remote_size: int,
    remote_modified_at: Any,
    metadata: Optional[Dict[str, Any]] = None,
) -> Any:
    """Observe a remote recording and persist its filename-derived metadata.

    Supports multipart recordings by preserving:
        - source_call_id
        - parent_call_id
        - segment_number
        - total_segments
        - recording_scope

    Existing ingestion behavior is preserved:
        - Existing discovered/download_failed recordings are re-observed.
        - Stable observations increment only when size and mtime are unchanged.
        - Changed recordings return to discovered state.
        - Download attempts are reset when the remote file changes.
    """
    now = utc_now()
    metadata = dict(metadata or {})

    # Normalize multipart metadata fields
    segment_number = (
        int(metadata["segment_number"])
        if metadata.get("segment_number") not in (None, "")
        else None
    )

    total_segments = (
        int(metadata["total_segments"])
        if metadata.get("total_segments") not in (None, "")
        else None
    )

    fetch_query = """
        SELECT *
        FROM IngestedRecordings
        WHERE source = ? AND remote_path = ?
    """

    row = conn.execute(fetch_query, (source, remote_path)).fetchone()

    if row is None:
        conn.execute(
            """
            INSERT INTO IngestedRecordings (
                source,
                remote_path,
                filename,
                source_call_id,
                record_id,
                agent_username,
                source_linkedid,
                source_interaction_id,
                source_session_id,
                source_uniqueid,
                source_conversation_id,
                parent_call_id,
                segment_number,
                total_segments,
                recording_scope,
                call_ended_at,
                loan_type_hint,
                call_started_at,
                lead_phone,
                remote_size,
                remote_modified_at,
                metadata_json,
                discovered_at,
                updated_at
            )
            VALUES (
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?
            )
            """,
            (
                source,
                remote_path,
                filename,
                metadata.get("source_call_id"),
                metadata.get("record_id"),
                metadata.get("agent_username"),
                metadata.get("linkedid"),
                metadata.get("interaction_id"),
                metadata.get("session_id"),
                metadata.get("uniqueid"),
                metadata.get("conversation_id"),
                metadata.get("parent_call_id"),
                segment_number,
                total_segments,
                metadata.get("recording_scope"),
                metadata.get("call_ended_at"),
                metadata.get("loan_hint"),
                metadata.get("call_started_at"),
                metadata.get("lead_phone"),
                remote_size,
                remote_modified_at,
                json.dumps(metadata),
                now,
                now,
            ),
        )

    elif row["status"] in {"discovered", "download_failed"}:
        unchanged = (
            row["remote_size"] == remote_size
            and row["remote_modified_at"] == remote_modified_at
        )

        observations = row["stable_observations"] + 1 if unchanged else 1

        conn.execute(
            """
            UPDATE IngestedRecordings
            SET
                remote_size = ?,
                remote_modified_at = ?,
                stable_observations = ?,
                source_call_id = ?,
                record_id = ?,
                agent_username = ?,
                parent_call_id = ?,
                segment_number = ?,
                total_segments = ?,
                recording_scope = ?,
                metadata_json = ?,
                updated_at = ?,
                status = CASE
                    WHEN ? THEN status
                    ELSE 'discovered'
                END,
                download_attempts = CASE
                    WHEN ? THEN download_attempts
                    ELSE 0
                END
            WHERE ingestion_id = ?
            """,
            (
                remote_size,
                remote_modified_at,
                observations,
                metadata.get("source_call_id"),
                metadata.get("record_id"),
                metadata.get("agent_username"),
                metadata.get("parent_call_id"),
                segment_number,
                total_segments,
                metadata.get("recording_scope"),
                json.dumps(metadata),
                now,
                unchanged,
                unchanged,
                row["ingestion_id"],
            ),
        )

    conn.commit()

    return conn.execute(fetch_query, (source, remote_path)).fetchone()


def enqueue_local_recording(
    conn, *, queue_id, filename, local_path, size, metadata, checksum=None
):
    """Add an already-persisted upload to the same durable worker queue as SFTP."""
    now = utc_now()

    metadata = dict(metadata or {})

    parent_call_id = metadata.get("parent_call_id")
    source_call_id = metadata.get("source_call_id") or queue_id

    segment_number = metadata.get("segment_number")
    if segment_number not in (None, ""):
        segment_number = int(segment_number)

    total_segments = metadata.get("total_segments")
    if total_segments not in (None, ""):
        total_segments = int(total_segments)

    metadata["parent_call_id"] = parent_call_id
    metadata["source_call_id"] = source_call_id
    metadata["segment_number"] = segment_number
    metadata["total_segments"] = total_segments

    conn.execute(
        """INSERT INTO IngestedRecordings
           (source, remote_path, filename, source_call_id, record_id,
            agent_username, source_linkedid, source_interaction_id,
            source_session_id, source_uniqueid, source_conversation_id,
            call_group_id, loan_type_hint, call_started_at, lead_phone,
            remote_size, remote_modified_at, stable_observations, checksum_sha256,
            local_path, status, metadata_json, discovered_at, updated_at)
           VALUES
           ('dashboard_upload', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, 2, ?, ?, 'queued', ?, ?, ?)""",
        (
            f"upload://{queue_id}",
            filename,
            source_call_id,
            metadata.get("record_id"),
            metadata.get("agent_username"),
            metadata.get("linkedid"),
            metadata.get("interaction_id"),
            metadata.get("session_id"),
            metadata.get("uniqueid"),
            metadata.get("conversation_id"),
            parent_call_id,
            metadata.get("loan_hint"),
            metadata.get("call_started_at"),
            metadata.get("lead_phone"),
            size,
            int(datetime.now(timezone.utc).timestamp()),
            checksum,
            str(local_path),
            json.dumps(metadata),
            now,
            now,
        ),
    )

    conn.commit()


ALLOWED_STATUSES = {
    "discovered", "queued", "downloading", "transcribing", "grading",
    "completed", "failed",
    # Accepted while older rows/connectors are migrated.
    "downloaded", "download_failed", "processing", "process_failed",
}


def update_ingestion_status(conn, ingestion_id, status, *, checksum=None,
                            local_path=None, error=None):
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid ingestion status: {status}")
    conn.execute(
        """UPDATE IngestedRecordings SET status=?,
           checksum_sha256=COALESCE(?, checksum_sha256),
           local_path=COALESCE(?, local_path), last_error=?,
           attempts=attempts + CASE WHEN ? IN ('downloading','transcribing','processing') THEN 1 ELSE 0 END,
           download_attempts=download_attempts + CASE WHEN ?='downloading' THEN 1 ELSE 0 END,
           processing_attempts=processing_attempts + CASE WHEN ? IN ('transcribing','processing') THEN 1 ELSE 0 END,
           next_attempt_at=NULL, updated_at=? WHERE ingestion_id=?""",
        (status, checksum, local_path, error, status, status, status, utc_now(), ingestion_id),
    )
    conn.commit()


def recover_stale_processing(conn, stale_minutes: int):
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat()
    cursor = conn.execute(
        """UPDATE IngestedRecordings SET status='queued',
           last_error='Worker lease expired; returned to queue',
           processing_attempts=CASE WHEN processing_attempts > 0 THEN processing_attempts-1 ELSE 0 END,
           next_attempt_at=?, updated_at=?
           WHERE status IN ('transcribing','processing') AND updated_at < ?""",
        (utc_now(), utc_now(), cutoff),
    )
    conn.commit()
    return cursor.rowcount


def claim_ingestion_batch(conn, limit: int, max_attempts: int):
    """Atomically claim work; PostgreSQL uses SKIP LOCKED for multiple workers."""
    if conn.backend == "postgres":
        conn.execute("BEGIN")
        rows = conn.execute(
            """SELECT * FROM IngestedRecordings
               WHERE status IN ('queued','failed','downloaded','process_failed')
                 AND processing_attempts < ?
                 AND COALESCE(transcription_status, '') <> 'completed'
                 AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
               ORDER BY discovered_at FOR UPDATE SKIP LOCKED LIMIT ?""",
            (max_attempts, utc_now(), limit),
        ).fetchall()
    else:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """SELECT * FROM IngestedRecordings
               WHERE status IN ('queued','failed','downloaded','process_failed')
                 AND processing_attempts < ?
                 AND COALESCE(transcription_status, '') <> 'completed'
                 AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
               ORDER BY discovered_at LIMIT ?""",
            (max_attempts, utc_now(), limit),
        ).fetchall()
    for row in rows:
        conn.execute(
            """UPDATE IngestedRecordings SET status='transcribing',
               processing_attempts=processing_attempts+1, attempts=attempts+1,
               last_error=NULL, next_attempt_at=NULL, updated_at=? WHERE ingestion_id=?""",
            (utc_now(), row["ingestion_id"]),
        )
    conn.commit()
    return rows


def requeue_ingestion(conn, ingestion_id: int, error: str, retry_seconds: int) -> None:
    """Return transient transcription failures to the queue without exhausting attempts."""
    retry_at = (datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)).isoformat()
    conn.execute(
        """UPDATE IngestedRecordings SET status='queued', last_error=?,
           processing_attempts=CASE WHEN processing_attempts > 0 THEN processing_attempts-1 ELSE 0 END,
           next_attempt_at=?, updated_at=? WHERE ingestion_id=?""",
        (error[:1000], retry_at, utc_now(), ingestion_id),
    )
    conn.commit()


def save_evaluation(conn, call_uuid, metadata, transcript, analysis):
    agent_name = metadata.get("agent_name") or analysis.get("agent_name")
    # Retained only for schema compatibility; empathy is no longer graded.
    empathy_score = None
    conn.execute(
        """INSERT INTO CallEvaluations
           (call_uuid, call_group_id, agent_name, agent_id, lead_phone, call_date,
            call_timestamp, duration_seconds, hangup_source, transfer_destination,
            detected_loan_type, category, transcription_text, qa_score,
            qa_feedback, qa_summary, grading_json, conversion_status, empathy_score,
            review_status, rubric_version, model_name, calibration_program,
            overall_status, pass_rate_credit)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(call_uuid) DO UPDATE SET
            call_group_id=excluded.call_group_id,
            agent_name=excluded.agent_name, agent_id=excluded.agent_id,
            lead_phone=excluded.lead_phone, call_date=excluded.call_date,
            duration_seconds=excluded.duration_seconds,
            hangup_source=excluded.hangup_source,
            transfer_destination=excluded.transfer_destination,
            detected_loan_type=excluded.detected_loan_type, category=excluded.category,
            transcription_text=excluded.transcription_text, qa_score=excluded.qa_score,
            qa_feedback=excluded.qa_feedback, qa_summary=excluded.qa_summary,
            grading_json=excluded.grading_json,
            conversion_status=excluded.conversion_status,
            empathy_score=excluded.empathy_score, review_status=excluded.review_status,
            reviewed_by=NULL, reviewed_at=NULL, rubric_version=excluded.rubric_version,
            model_name=excluded.model_name,
            calibration_program=excluded.calibration_program,
            overall_status=excluded.overall_status,
            pass_rate_credit=excluded.pass_rate_credit""",
        (call_uuid, metadata.get("call_group_id"), agent_name, metadata.get("agent_id"), metadata.get("lead_phone"),
         metadata.get("call_date"), utc_now(), metadata.get("duration"),
         metadata.get("hangup"), metadata.get("transfer_ext"), analysis.get("loan_type"),
         analysis.get("category", "no evaluation"), transcript, analysis.get("score"),
         analysis.get("areas_of_improvement"), analysis.get("summary"),
         json.dumps(analysis), analysis.get("conversion_status", "unknown"), empathy_score,
         "needs_review" if analysis.get("review_required") else "pending",
         analysis.get("rubric_version"), analysis.get("model_name"),
         analysis.get("program"), analysis.get("overall_status"),
         None if analysis.get("pass_rate_credit") is None else int(bool(analysis.get("pass_rate_credit")))),
    )
    conn.commit()


def save_non_idr_shadow(conn, evaluation_id: int, call_group_id: str,
                        classification: dict, grading: dict | None,
                        official_score: int | None, call_end: dict | None = None,
                        outcome: dict | None = None):
    now = utc_now()

    grading = grading or {}
    call_end = call_end or {}
    outcome = outcome or {}
    conn.execute(
        """INSERT INTO NonIDRScriptEvaluations
           (evaluation_id, call_group_id, detected_program, primary_program,
            program_confidence, classification_status, classification_method,
            classification_evidence, transition_detected, script_version,
            shadow_score, official_score, criteria_json, call_end_reason,
            hangup_detected, hangup_party, hangup_confidence, hangup_evidence,
            last_completed_script_step, call_duration_seconds,
            agent_termination_flag, qa_outcome, non_gradable_reason, gradable,
            termination_stage, termination_confidence, termination_evidence,
            duration_seconds, excluded_from_agent_score, manual_review_required,
            created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(call_group_id) DO UPDATE SET
            evaluation_id=excluded.evaluation_id,
            detected_program=excluded.detected_program,
            primary_program=CASE WHEN NonIDRScriptEvaluations.manual_override=1
                                 THEN NonIDRScriptEvaluations.primary_program
                                 ELSE excluded.primary_program END,
            program_confidence=excluded.program_confidence,
            classification_status=CASE WHEN NonIDRScriptEvaluations.manual_override=1
                                       THEN NonIDRScriptEvaluations.classification_status
                                       ELSE excluded.classification_status END,
            classification_method=excluded.classification_method,
            classification_evidence=excluded.classification_evidence,
            transition_detected=excluded.transition_detected,
            script_version=CASE WHEN NonIDRScriptEvaluations.manual_override=1
                                THEN NonIDRScriptEvaluations.script_version
                                ELSE excluded.script_version END,
            shadow_score=CASE WHEN NonIDRScriptEvaluations.manual_override=1
                              THEN NonIDRScriptEvaluations.shadow_score
                              ELSE excluded.shadow_score END,
            official_score=excluded.official_score,
            call_end_reason=CASE WHEN NonIDRScriptEvaluations.hangup_manual_override=1
                                 THEN NonIDRScriptEvaluations.call_end_reason
                                 ELSE excluded.call_end_reason END,
            hangup_detected=CASE WHEN NonIDRScriptEvaluations.hangup_manual_override=1
                                 THEN NonIDRScriptEvaluations.hangup_detected
                                 ELSE excluded.hangup_detected END,
            hangup_party=CASE WHEN NonIDRScriptEvaluations.hangup_manual_override=1
                              THEN NonIDRScriptEvaluations.hangup_party
                              ELSE excluded.hangup_party END,
            hangup_confidence=excluded.hangup_confidence,
            hangup_evidence=excluded.hangup_evidence,
            last_completed_script_step=excluded.last_completed_script_step,
            call_duration_seconds=excluded.call_duration_seconds,
            agent_termination_flag=excluded.agent_termination_flag,
            qa_outcome=CASE WHEN NonIDRScriptEvaluations.outcome_manual_override=1
                            THEN NonIDRScriptEvaluations.qa_outcome
                            ELSE excluded.qa_outcome END,
            non_gradable_reason=CASE WHEN NonIDRScriptEvaluations.outcome_manual_override=1
                                     THEN NonIDRScriptEvaluations.non_gradable_reason
                                     ELSE excluded.non_gradable_reason END,
            gradable=CASE WHEN NonIDRScriptEvaluations.outcome_manual_override=1
                          THEN NonIDRScriptEvaluations.gradable ELSE excluded.gradable END,
            termination_stage=excluded.termination_stage,
            termination_confidence=excluded.termination_confidence,
            termination_evidence=excluded.termination_evidence,
            duration_seconds=excluded.duration_seconds,
            excluded_from_agent_score=CASE WHEN NonIDRScriptEvaluations.outcome_manual_override=1
                                           THEN NonIDRScriptEvaluations.excluded_from_agent_score
                                           ELSE excluded.excluded_from_agent_score END,
            manual_review_required=CASE WHEN NonIDRScriptEvaluations.outcome_manual_override=1
                                        THEN NonIDRScriptEvaluations.manual_review_required
                                        ELSE excluded.manual_review_required END,
            criteria_json=CASE WHEN NonIDRScriptEvaluations.manual_override=1
                               THEN NonIDRScriptEvaluations.criteria_json
                               ELSE excluded.criteria_json END,
            updated_at=excluded.updated_at""",
        (
            evaluation_id, call_group_id, classification["detected_program"],
            classification["primary_program"], classification["program_confidence"],
            classification["classification_status"],
            classification["classification_method"],
            json.dumps(classification.get("classification_evidence") or []),
            int(bool(classification.get("transition_detected"))),
            grading.get("script_version"), grading.get("score"), official_score,
            json.dumps(grading.get("criteria") or []), call_end.get("call_end_reason"),
            int(bool(call_end.get("hangup_detected"))), call_end.get("hangup_party"),
            call_end.get("hangup_confidence"),
            json.dumps(call_end.get("hangup_evidence") or []),
            call_end.get("last_completed_script_step"),
            call_end.get("call_duration_seconds"),
            call_end.get("agent_termination_flag"), outcome.get("qa_outcome"),
            outcome.get("non_gradable_reason"), int(bool(outcome.get("gradable"))),
            outcome.get("termination_stage"), outcome.get("termination_confidence"),
            json.dumps(outcome.get("termination_evidence") or []),
            outcome.get("duration_seconds"),
            int(bool(outcome.get("excluded_from_agent_score", True))),
            int(bool(outcome.get("manual_review_required"))), now, now,
        ),
    )
    conn.commit()


def override_non_idr_classification(conn, call_group_id: str, program: str,
                                    reason: str, reviewer: str):
    program = program.strip().upper()
    reason, reviewer = reason.strip(), reviewer.strip()
    if program == "MAGVA":
        program = "MAGNOLIA"
    if program not in {"DEBT", "VA", "MAGNOLIA", "UNKNOWN_SCRIPT"}:
        raise ValueError("Invalid non-IDR program override.")
    if not reason or not reviewer:
        raise ValueError("Reviewer and override reason are required.")
    row = conn.execute(
        "SELECT primary_program FROM NonIDRScriptEvaluations WHERE call_group_id=?",
        (call_group_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Non-IDR shadow evaluation not found.")
    from non_idr_rubrics import SCRIPT_VERSIONS
    conn.execute(
        """UPDATE NonIDRScriptEvaluations SET primary_program=?,
           classification_status='manual_override', classification_method='manual_override',
           script_version=?, shadow_score=NULL, criteria_json='[]', manual_override=1,
           override_reason=?, reviewed_by=?, reviewed_at=?, updated_at=?
           WHERE call_group_id=?""",
        (program, SCRIPT_VERSIONS.get(program), reason, reviewer,
         utc_now(), utc_now(), call_group_id),
    )
    conn.commit()


def override_non_idr_hangup(conn, call_group_id: str, call_end_reason: str,
                            hangup_party: str, reason: str, reviewer: str):
    valid_reasons = {
        "COMPLETED", "CUSTOMER_HANGUP", "AGENT_HANGUP", "DISCONNECTED",
        "POSSIBLE_HANGUP", "UNKNOWN_END_REASON",
    }
    call_end_reason = call_end_reason.strip().upper()
    hangup_party = hangup_party.strip().upper()
    reason, reviewer = reason.strip(), reviewer.strip()
    if call_end_reason not in valid_reasons:
        raise ValueError("Invalid call-end reason.")
    if hangup_party not in {"CUSTOMER", "AGENT", "UNKNOWN"}:
        raise ValueError("Invalid hangup party.")
    if not reason or not reviewer:
        raise ValueError("Reviewer and hangup override reason are required.")
    if call_end_reason not in {"CUSTOMER_HANGUP", "AGENT_HANGUP"}:
        hangup_party = "UNKNOWN"
    cursor = conn.execute(
        """UPDATE NonIDRScriptEvaluations SET call_end_reason=?,
           hangup_detected=?, hangup_party=?, hangup_manual_override=1,
           hangup_override_reason=?, hangup_reviewed_by=?, hangup_reviewed_at=?,
           updated_at=? WHERE call_group_id=?""",
        (call_end_reason, int(call_end_reason != "COMPLETED"), hangup_party,
         reason, reviewer, utc_now(), utc_now(), call_group_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("Non-IDR shadow evaluation not found.")
    conn.commit()


def override_non_idr_outcome(conn, call_group_id: str, qa_outcome: str,
                             non_gradable_reason: str | None,
                             reason: str, reviewer: str):
    qa_outcome = qa_outcome.strip().upper()
    non_gradable_reason = (non_gradable_reason or "").strip().upper() or None
    reason, reviewer = reason.strip(), reviewer.strip()
    valid_outcomes = {"PASS", "FAIL", "NOT_GRADABLE", "NEEDS_REVIEW"}
    valid_reasons = {
        "CUSTOMER_HANGUP", "EARLY_TERMINATION", "TECHNICAL_DISCONNECTION",
        "NO_CUSTOMER_CONNECTION", "VOICEMAIL_OR_ANSWERING_MACHINE", "WRONG_NUMBER",
        "LANGUAGE_BARRIER", "UNUSABLE_AUDIO", "INSUFFICIENT_CONVERSATION",
        "DUPLICATE_RECORDING", "UNKNOWN_TERMINATION",
    }
    if qa_outcome not in valid_outcomes:
        raise ValueError("Invalid non-IDR QA outcome.")
    if qa_outcome in {"NOT_GRADABLE", "NEEDS_REVIEW"} and non_gradable_reason not in valid_reasons:
        raise ValueError("A valid non-gradable reason is required.")
    if not reason or not reviewer:
        raise ValueError("Reviewer and outcome override reason are required.")
    gradable = qa_outcome in {"PASS", "FAIL"}
    cursor = conn.execute(
        """UPDATE NonIDRScriptEvaluations SET qa_outcome=?, non_gradable_reason=?,
           gradable=?, excluded_from_agent_score=?, manual_review_required=?,
           outcome_manual_override=1, outcome_override_reason=?, outcome_reviewed_by=?,
           outcome_reviewed_at=?, updated_at=? WHERE call_group_id=?""",
        (qa_outcome, None if gradable else non_gradable_reason, int(gradable),
         int(not gradable), int(qa_outcome == "NEEDS_REVIEW"), reason, reviewer,
         utc_now(), utc_now(), call_group_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("Non-IDR shadow evaluation not found.")
    conn.commit()


def submit_review(conn, evaluation_id, reviewer, action, notes, new_score=None):
    reviewer, notes = reviewer.strip(), notes.strip()
    if not reviewer or not notes:
        raise ValueError("Reviewer and review notes are required.")
    if action not in {"approved", "overridden"}:
        raise ValueError("Review action must be approved or overridden.")
    row = conn.execute(
        "SELECT qa_score FROM CallEvaluations WHERE evaluation_id=?", (evaluation_id,)
    ).fetchone()
    if row is None:
        raise ValueError("Evaluation not found.")
    previous_score = row["qa_score"]
    if action == "overridden":
        if new_score is None or not 0 <= int(new_score) <= 100:
            raise ValueError("Override score must be between 0 and 100.")
        final_score = int(new_score)
    else:
        final_score = previous_score
    now = utc_now()
    conn.execute(
        """UPDATE CallEvaluations SET qa_score=?, review_status=?, reviewed_by=?,
           reviewed_at=? WHERE evaluation_id=?""",
        (final_score, action, reviewer, now, evaluation_id),
    )
    conn.execute(
        """INSERT INTO EvaluationReviews
           (evaluation_id, reviewer, action, previous_score, new_score, notes, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (evaluation_id, reviewer, action, previous_score, final_score, notes, now),
    )
    conn.commit()


def fetch_rows(sql: str, params=()):
    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) if isinstance(row, sqlite3.Row) else row.as_dict() for row in rows]
    finally:
        conn.close()
