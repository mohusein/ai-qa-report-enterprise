"""Database access supporting SQLite for tests and PostgreSQL for production."""
from __future__ import annotations

import json
import hashlib
import os
import re
import sqlite3
from uuid import uuid4
from decimal import Decimal
from datetime import datetime, timedelta, timezone

import config

DB_PATH = config.DB_PATH  # compatibility for tests and local overrides

#modifed the group to accept multiple segmented files
_INGESTION_GROUP_COLUMNS = {

    "lead_id": "TEXT",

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
    "backup_status": "TEXT NOT NULL DEFAULT 'pending'",
    "backup_attempts": "INTEGER NOT NULL DEFAULT 0",
    "backup_remote_path": "TEXT",
    "backup_checksum_sha256": "TEXT",
    "backup_error": "TEXT",
    "backed_up_at": "TEXT",
    "raw_disposition": "TEXT",
    "canonical_disposition": "TEXT",
    "disposition_description": "TEXT",
    "disposition_resolution_status": "TEXT",
    "disposition_source_table": "TEXT",
    "disposition_source_call_id": "TEXT",
    "agent_correlation_status": "TEXT",
    "agent_correlation_method": "TEXT",
    "agent_correlation_reason": "TEXT",
    "agent_correlated_at": "TEXT",
    "processing_token": "TEXT",
}



def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def rubric_score(grading: dict) -> int | None:
    """Calculate the visible score from applicable saved rubric criteria."""
    if any(
        isinstance(item, dict) and str(item.get("status") or "").lower() == "review_required"
        for item in (grading.get("criteria") or [])
    ):
        return None
    criteria = [
        item for item in (grading.get("criteria") or [])
        if isinstance(item, dict) and item.get("status") != "not_applicable"
    ]
    if not criteria:
        return None
    earned = sum(
        1 if item.get("status") == "pass" else .5 if item.get("status") == "partial" else 0
        for item in criteria
    )
    return round(earned / len(criteria) * 100)


def _backfill_rubric_scores(conn) -> int:
    rows = conn.execute(
        "SELECT evaluation_id, grading_json FROM CallEvaluations "
        "WHERE qa_score IS NULL AND grading_json IS NOT NULL"
    )
    updated = 0
    for row in rows:
        try:
            score = rubric_score(json.loads(row["grading_json"] or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if score is not None:
            conn.execute(
                "UPDATE CallEvaluations SET qa_score=? WHERE evaluation_id=?",
                (score, row["evaluation_id"]),
            )
            updated += 1
    return updated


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

    def close(self) -> None:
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
    qa_score REAL, qa_feedback TEXT, qa_summary TEXT, grading_json TEXT,
    conversion_status TEXT NOT NULL DEFAULT 'unknown', empathy_score INTEGER,
    review_status TEXT NOT NULL DEFAULT 'pending', reviewed_by TEXT,
    reviewed_at TEXT, rubric_version TEXT, model_name TEXT,
    calibration_program TEXT, overall_status TEXT, pass_rate_credit INTEGER,
    automated_score REAL, automated_result TEXT, final_result TEXT,
    review_required INTEGER NOT NULL DEFAULT 0, reviewed INTEGER NOT NULL DEFAULT 0,
    decision_source TEXT NOT NULL DEFAULT 'automatic',
    source_dialer TEXT, campaign_id TEXT, list_id TEXT,
    selected_calibration TEXT, calibration_selection_method TEXT,
    calibration_key TEXT, calibration_selection_reason TEXT,
    calibration_routing_error TEXT, recording_id TEXT, disposition TEXT,
    transcript_status TEXT, transcript_length INTEGER, grading_status TEXT,
    review_reason TEXT, processing_error TEXT, is_gradable INTEGER,
    non_gradable_reason_code TEXT, non_gradable_reason_detail TEXT,
    audio_format TEXT, audio_duration_seconds REAL,
    audio_validation_status TEXT, transcript_word_count INTEGER,
    agent_correlation_status TEXT, agent_correlation_method TEXT,
    agent_correlation_reason TEXT, agent_correlated_at TEXT,
    grading_version TEXT, regraded_at TEXT, regrade_status TEXT, regrade_error TEXT
);

CREATE TABLE IF NOT EXISTS WorkerMetricsSnapshots (
    worker_id TEXT PRIMARY KEY,
    snapshot_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS TokenCostRecords (
    request_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    uncached_input_tokens BIGINT NOT NULL CHECK (uncached_input_tokens >= 0),
    cached_input_tokens BIGINT NOT NULL CHECK (cached_input_tokens >= 0),
    output_tokens BIGINT NOT NULL CHECK (output_tokens >= 0),
    uncached_input_rate TEXT NOT NULL,
    cached_input_rate TEXT NOT NULL,
    output_rate TEXT NOT NULL,
    request_cost TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_token_cost_call
    ON TokenCostRecords(call_id);

CREATE INDEX IF NOT EXISTS idx_token_cost_recorded
    ON TokenCostRecords(recorded_at);

CREATE TABLE IF NOT EXISTS EvaluationGradeHistory (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT, evaluation_id INTEGER NOT NULL,
    call_uuid TEXT NOT NULL, grading_version TEXT, snapshot_json TEXT NOT NULL,
    replaced_at TEXT NOT NULL, regrade_job_id INTEGER
);
CREATE TABLE IF NOT EXISTS RegradeJobs (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT, grading_version TEXT NOT NULL,
    status TEXT NOT NULL, batch_size INTEGER NOT NULL DEFAULT 10,
    total_recordings INTEGER NOT NULL DEFAULT 0, eligible_recordings INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS RegradeItems (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL,
    evaluation_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0, previous_grading_version TEXT,
    expected_grading_sha256 TEXT, result_grading_sha256 TEXT, lease_token TEXT,
    budget_usage_json TEXT, expected_evaluation_sha256 TEXT, expected_source_sha256 TEXT,
    result_evaluation_sha256 TEXT,
    next_attempt_at TEXT,
    new_grading_version TEXT, calibration_used TEXT, calibration_version TEXT,
    transcription_model TEXT, grading_model TEXT, final_score REAL, final_result TEXT,
    error TEXT, started_at TEXT, completed_at TEXT, updated_at TEXT NOT NULL,
    UNIQUE(job_id, evaluation_id)
);
CREATE TABLE IF NOT EXISTS RegradeAttemptHistory (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL, item_id INTEGER NOT NULL, evaluation_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL, lease_token TEXT NOT NULL UNIQUE,
    started_at TEXT NOT NULL, completed_at TEXT NOT NULL,
    outcome TEXT NOT NULL, error_code TEXT, budget_usage_json TEXT NOT NULL,
    elapsed_seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS RegradeRepairHistory (
    repair_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL, item_id INTEGER NOT NULL, evaluation_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL, repair_code TEXT NOT NULL,
    original_error_code TEXT NOT NULL, evaluation_sha256 TEXT NOT NULL,
    source_sha256 TEXT NOT NULL, repair_evidence_json TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(job_id,item_id,attempt_number,repair_code)
);
CREATE TABLE IF NOT EXISTS EvaluationReviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER NOT NULL, reviewer TEXT NOT NULL, action TEXT NOT NULL,
    previous_score INTEGER, new_score INTEGER, notes TEXT NOT NULL,
    previous_result TEXT, new_result TEXT, decision_source TEXT NOT NULL DEFAULT 'manual',
    request_fingerprint TEXT, reviewer_identity_verified INTEGER NOT NULL DEFAULT 1,
    reviewer_identity_source TEXT, review_auth_mode TEXT, request_metadata_json TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (evaluation_id) REFERENCES CallEvaluations(evaluation_id)
);
CREATE TABLE IF NOT EXISTS AgentCorrelationAudit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingestion_id INTEGER NOT NULL, evaluation_id INTEGER,
    source TEXT NOT NULL, previous_agent_name TEXT, new_agent_name TEXT,
    correlation_status TEXT NOT NULL, correlation_method TEXT,
    correlation_reason TEXT, created_at TEXT NOT NULL,
    UNIQUE(ingestion_id, correlation_status, new_agent_name)
);
CREATE TABLE IF NOT EXISTS IngestedRecordings (
    ingestion_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL, remote_path TEXT NOT NULL, filename TEXT NOT NULL,
    source_call_id TEXT, record_id TEXT, agent_username TEXT, lead_id TEXT,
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
    backup_status TEXT NOT NULL DEFAULT 'pending',
    backup_attempts INTEGER NOT NULL DEFAULT 0,
    backup_remote_path TEXT, backup_checksum_sha256 TEXT,
    backup_error TEXT, backed_up_at TEXT,
    last_error TEXT, metadata_json TEXT NOT NULL DEFAULT '{}',
    raw_disposition TEXT, canonical_disposition TEXT,
    disposition_description TEXT, disposition_resolution_status TEXT,
    disposition_source_table TEXT, disposition_source_call_id TEXT,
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
    expected_segment_count INTEGER, grading_attempts INTEGER NOT NULL DEFAULT 0,
    group_status TEXT NOT NULL DEFAULT 'accumulating',
    ready_after TEXT NOT NULL, combined_transcript TEXT,
    last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS RegradeClaims (
    call_group_id TEXT PRIMARY KEY,
    claim_token TEXT NOT NULL,
    heartbeat_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS CallGroupRecordings (
    call_group_id TEXT NOT NULL,
    ingestion_id BIGINT NOT NULL UNIQUE,
    segment_order INTEGER,
    created_at TEXT NOT NULL,
    PRIMARY KEY (call_group_id, ingestion_id),
    FOREIGN KEY (call_group_id) REFERENCES CallGroups(call_group_id),
    FOREIGN KEY (ingestion_id) REFERENCES IngestedRecordings(ingestion_id)
);

CREATE TABLE IF NOT EXISTS DevelopmentCallDecisions (
    ingestion_id BIGINT NOT NULL,
    category TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'declined')),
    estimated_cost TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (ingestion_id, category)
);

CREATE TABLE IF NOT EXISTS TokenCostRecords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    call_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    uncached_input_tokens INTEGER NOT NULL DEFAULT 0,
    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    uncached_input_rate TEXT NOT NULL,
    cached_input_rate TEXT NOT NULL,
    output_rate TEXT NOT NULL,
    request_cost TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_token_cost_call_id
ON TokenCostRecords(call_id);
CREATE INDEX IF NOT EXISTS idx_agent_score ON CallEvaluations(agent_name, qa_score);
CREATE INDEX IF NOT EXISTS idx_call_date ON CallEvaluations(call_date);
CREATE INDEX IF NOT EXISTS idx_evaluation_timestamp ON CallEvaluations(call_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_evaluation_category ON CallEvaluations(category, call_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_ingestion_status ON IngestedRecordings(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_ingestion_claim ON IngestedRecordings(status, discovered_at);
CREATE INDEX IF NOT EXISTS idx_ingestion_source_call
    ON IngestedRecordings(source, source_call_id) WHERE source_call_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_ingestion_checksum
    ON IngestedRecordings(checksum_sha256) WHERE checksum_sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_group_ready ON CallGroups(group_status, ready_after);
CREATE INDEX IF NOT EXISTS idx_group_source_conversation
    ON CallGroups(source, source_identifier_type, source_conversation_id);
CREATE INDEX IF NOT EXISTS idx_group_membership ON CallGroupRecordings(call_group_id, segment_order);
"""

POSTGRES_SCHEMA = SQLITE_SCHEMA.replace(
    "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"
).replace("call_timestamp TEXT DEFAULT (datetime('now'))", "call_timestamp TEXT")


def init_db():
    conn = get_connection()
    try:
        if conn.backend == "postgres":
            # Serialize schema changes before any DDL or migration checks.
            conn.execute("SELECT pg_advisory_xact_lock(48291037)")
        conn.executescript(POSTGRES_SCHEMA if conn.backend == "postgres" else SQLITE_SCHEMA)
        if conn.backend == "sqlite":
            _migrate_sqlite(conn)
        else:
            conn.execute(
                "ALTER TABLE CallEvaluations ALTER COLUMN qa_score TYPE DOUBLE PRECISION "
                "USING qa_score::double precision"
            )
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
                "automated_score": "REAL",
                "automated_result": "TEXT",
                "final_result": "TEXT",
                "review_required": "INTEGER NOT NULL DEFAULT 0",
                "reviewed": "INTEGER NOT NULL DEFAULT 0",
                "decision_source": "TEXT NOT NULL DEFAULT 'automatic'",
                "source_dialer": "TEXT",
                "campaign_id": "TEXT",
                "list_id": "TEXT",
                "selected_calibration": "TEXT",
                "calibration_selection_method": "TEXT",
                "calibration_key": "TEXT",
                "calibration_selection_reason": "TEXT",
                "calibration_routing_error": "TEXT",
                "recording_id": "TEXT",
                "disposition": "TEXT",
                "transcript_status": "TEXT",
                "transcript_length": "INTEGER",
                "grading_status": "TEXT",
                "review_reason": "TEXT",
                "processing_error": "TEXT",
                "is_gradable": "INTEGER",
                "non_gradable_reason_code": "TEXT",
                "non_gradable_reason_detail": "TEXT",
                "audio_format": "TEXT",
                "audio_duration_seconds": "REAL",
                "audio_validation_status": "TEXT",
                "transcript_word_count": "INTEGER",
                "grading_version": "TEXT",
                "regraded_at": "TEXT",
                "regrade_status": "TEXT",
                "regrade_error": "TEXT",
                "agent_correlation_status": "TEXT",
                "agent_correlation_method": "TEXT",
                "agent_correlation_reason": "TEXT",
                "agent_correlated_at": "TEXT",
            }.items():
                conn.execute(
                    f"ALTER TABLE CallEvaluations ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            for name, definition in _INGESTION_GROUP_COLUMNS.items():
                conn.execute(
                    f"ALTER TABLE IngestedRecordings ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            for name, definition in {
                "previous_result": "TEXT", "new_result": "TEXT",
                "decision_source": "TEXT NOT NULL DEFAULT 'manual'",
                "request_fingerprint": "TEXT",
                "reviewer_identity_verified": "INTEGER NOT NULL DEFAULT 1",
                "reviewer_identity_source": "TEXT",
                "review_auth_mode": "TEXT",
                "request_metadata_json": "TEXT",
            }.items():
                conn.execute(
                    f"ALTER TABLE EvaluationReviews ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
            conn.execute(
                """CREATE OR REPLACE FUNCTION qa_fill_ingestion_lead_id()
                   RETURNS trigger AS $$
                   BEGIN
                     IF NEW.lead_id IS NULL AND NEW.metadata_json IS NOT NULL THEN
                       NEW.lead_id := NULLIF(NEW.metadata_json::jsonb ->> 'lead_id', '');
                     END IF;
                     RETURN NEW;
                   END;
                   $$ LANGUAGE plpgsql"""
            )
            conn.execute("DROP TRIGGER IF EXISTS trg_fill_ingestion_lead_id ON IngestedRecordings")
            conn.execute(
                """CREATE TRIGGER trg_fill_ingestion_lead_id
                   BEFORE INSERT OR UPDATE OF metadata_json, lead_id ON IngestedRecordings
                   FOR EACH ROW EXECUTE FUNCTION qa_fill_ingestion_lead_id()"""
            )
        # Existing databases also need the group grading attempt counter.
        for column in ("expected_grading_sha256", "result_grading_sha256", "lease_token",
                       "budget_usage_json", "expected_evaluation_sha256", "expected_source_sha256",
                       "result_evaluation_sha256", "next_attempt_at"):
            if conn.backend == "postgres":
                conn.execute(f"ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS {column} TEXT")
            elif column not in {row[1] for row in conn.execute("PRAGMA table_info(RegradeItems)")}:
                conn.execute(f"ALTER TABLE RegradeItems ADD COLUMN {column} TEXT")
        # Add group grading columns to existing databases.
        if conn.backend == "postgres":
            conn.execute(
                "ALTER TABLE CallGroups ADD COLUMN IF NOT EXISTS "
                "grading_attempts INTEGER NOT NULL DEFAULT 0"
            )
            conn.execute(
                "ALTER TABLE CallGroups ADD COLUMN IF NOT EXISTS "
                "grading_token TEXT"
            )
        else:
            group_columns: set[str] = {
                row[1]
                for row in conn.execute("PRAGMA table_info(CallGroups)")
            }

            if "grading_attempts" not in group_columns:
                conn.execute(
                    "ALTER TABLE CallGroups ADD COLUMN "
                    "grading_attempts INTEGER NOT NULL DEFAULT 0"
                )

            if "grading_token" not in group_columns:
                conn.execute(
                    "ALTER TABLE CallGroups ADD COLUMN grading_token TEXT"
                )

        conn.execute(
            "UPDATE CallGroups SET grading_attempts=0 "
            "WHERE grading_attempts IS NULL"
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
            "CREATE INDEX IF NOT EXISTS idx_ingestion_source_record "
            "ON IngestedRecordings(source, record_id)",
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
            "CREATE INDEX IF NOT EXISTS idx_ingestion_disposition "
            "ON IngestedRecordings(source, canonical_disposition, disposition_resolution_status)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_disposition_call "
            "ON IngestedRecordings(source, disposition_source_call_id)",
            "CREATE INDEX IF NOT EXISTS idx_ingestion_source_lead "
            "ON IngestedRecordings(source, lead_id)",
        ):
            conn.execute(sql)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_evaluation_conversion "
            "ON CallEvaluations(conversion_status)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_review_request_fingerprint "
            "ON EvaluationReviews(request_fingerprint) WHERE request_fingerprint IS NOT NULL"
        )
        conn.execute(
            """UPDATE CallEvaluations SET
               automated_score=COALESCE(automated_score,qa_score),
               automated_result=COALESCE(automated_result,overall_status),
               final_result=COALESCE(final_result,overall_status),
               review_required=CASE
                   WHEN overall_status='REVIEW_REQUIRED'
                     OR review_status='needs_review'
                   THEN 1
                   ELSE review_required
               END
               WHERE
                   (automated_score IS NULL AND qa_score IS NOT NULL)
                   OR (automated_result IS NULL AND overall_status IS NOT NULL)
                   OR (final_result IS NULL AND overall_status IS NOT NULL)
                   OR (
                       (overall_status='REVIEW_REQUIRED'
                        OR review_status='needs_review')
                       AND COALESCE(review_required, 0) <> 1
                   )"""
        )

        conn.execute(
            """CREATE TABLE IF NOT EXISTS SchemaMigrations (
                migration_version TEXT PRIMARY KEY,
                completed_at TEXT NOT NULL
            )"""
        )

        _backfill_rubric_scores(conn)
        disposition_version = "disposition-backfill-v1"

        disposition_migration = conn.execute(
            "SELECT migration_version FROM SchemaMigrations WHERE migration_version=?",
            (disposition_version,),
        ).fetchone()

        if disposition_migration is None:
            disposition_report = _backfill_dispositions(conn)

            conn.execute(
                """INSERT INTO SchemaMigrations (migration_version, completed_at)
                   VALUES (?, ?)""",
                (disposition_version, utc_now()),
            )

            print(
                json.dumps(
                    {"event": "disposition_backfill", **disposition_report}
                ),
                flush=True,
            )
        lead_report = _backfill_lead_ids(conn)
        print(json.dumps({"event": "lead_id_backfill", **lead_report}), flush=True)

        migration_version = "numeric-score-v2"

        migration = conn.execute(
            "SELECT migration_version FROM SchemaMigrations WHERE migration_version=?",
            (migration_version,),
        ).fetchone()

        if migration is None:
            final_result_report = _backfill_final_results(conn)

            conn.execute(
                """INSERT INTO SchemaMigrations (migration_version, completed_at)
                   VALUES (?, ?)""",
                (migration_version, utc_now()),
            )

            print(
                json.dumps(
                    {"event": "final_result_backfill", **final_result_report}
                ),
                flush=True,
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _backfill_dispositions(conn) -> dict[str, int]:
    """Populate normalized fields without modifying original disposition metadata."""
    from dispositions import normalize_disposition

    rows = conn.execute(
        "SELECT ingestion_id, source, metadata_json, raw_disposition, canonical_disposition "
        "FROM IngestedRecordings WHERE canonical_disposition IS NULL"
    ).fetchall()
    changed = 0
    skipped_unverified = 0
    for row in rows:
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        raw = row["raw_disposition"] or metadata.get("raw_disposition")
        if not (raw and metadata.get("disposition_source_table") and metadata.get("disposition_source_call_id")):
            skipped_unverified += 1
            continue
        normalized = normalize_disposition(raw, row["source"])
        conn.execute(
            """UPDATE IngestedRecordings SET raw_disposition=?, canonical_disposition=?,
               disposition_description=?, disposition_resolution_status=?
               WHERE ingestion_id=? AND canonical_disposition IS NULL""",
            (
                normalized.raw_code, normalized.canonical_code, normalized.description,
                normalized.resolution_status, row["ingestion_id"],
            ),
        )
        changed += 1
    return {"inspected": len(rows), "changed": changed, "skipped_unverified": skipped_unverified}


def _backfill_lead_ids_sqlite(conn) -> dict[str, int]:
    """Retain SQLite support and ignore malformed or non-object metadata."""
    rows = conn.execute(
        "SELECT ingestion_id, metadata_json FROM IngestedRecordings WHERE lead_id IS NULL"
    ).fetchall()
    changed = 0
    for row in rows:
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(metadata, dict):
            continue
        lead_id = str(metadata.get("lead_id") or "").strip()
        if lead_id:
            conn.execute(
                "UPDATE IngestedRecordings SET lead_id=? WHERE ingestion_id=? AND lead_id IS NULL",
                (lead_id, row["ingestion_id"]),
            )
            changed += 1
    return {"inspected": len(rows), "changed": changed}


def _backfill_lead_ids(conn) -> dict[str, int]:
    """Backfill missing lead IDs directly from PostgreSQL JSON metadata."""

    if conn.backend != "postgres":
        return _backfill_lead_ids_sqlite(conn)

    inspected = conn.execute(
        """
        SELECT COUNT(*)
        FROM IngestedRecordings
        WHERE lead_id IS NULL
        """
    ).fetchone()[0]

    cursor = conn.execute(
        """
        UPDATE IngestedRecordings
        SET lead_id = NULLIF(
            BTRIM(metadata_json::jsonb ->> 'lead_id'),
            ''
        )
        WHERE lead_id IS NULL
          AND metadata_json IS NOT NULL
          AND NULLIF(
              BTRIM(metadata_json::jsonb ->> 'lead_id'),
              ''
          ) IS NOT NULL
        """
    )

    return {
        "inspected": inspected,
        "changed": cursor.rowcount,
    }


def _backfill_final_results(conn) -> dict[str, int]:
    """Idempotently normalize and audit every legacy result."""
    from final_result import determine_final_result, numeric_score, pass_rate_credit
    conn.execute("""CREATE TABLE IF NOT EXISTS FinalResultBackfillAudit (
        evaluation_id INTEGER NOT NULL,
        migration_version TEXT NOT NULL, previous_result TEXT,
        corrected_result TEXT NOT NULL, normalized_score REAL,
        corrected_at TEXT NOT NULL, PRIMARY KEY(evaluation_id, migration_version)
    )""")
    rows = conn.execute(
        "SELECT evaluation_id,qa_score,overall_status,grading_status,grading_json,"
        "review_status,decision_source,"
        "processing_error,calibration_routing_error,review_reason,transcript_status "
        "FROM CallEvaluations"
    ).fetchall()
    changed = 0
    for row in rows:
        if row["decision_source"] == "manual":
            continue
        try:
            grading = json.loads(row["grading_json"] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            grading = {}
        score = numeric_score(row["qa_score"])
        previous = row["overall_status"]
        final = "REVIEW_REQUIRED" if (
            previous == "REVIEW_REQUIRED" or row["review_status"] == "needs_review"
        ) else determine_final_result(
            score, is_hangup=previous == "HANGUP", is_gradable=previous != "NON_GRADABLE",
        )
        if previous != final or row["grading_status"] != final:
            changed += 1
            conn.execute(
                """INSERT INTO FinalResultBackfillAudit
                   (evaluation_id,migration_version,previous_result,corrected_result,
                    normalized_score,corrected_at) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(evaluation_id,migration_version) DO NOTHING""",
                (row["evaluation_id"], "numeric-score-v2", previous, final, score, utc_now()),
            )
        credit = None if pass_rate_credit(final) is None else int(pass_rate_credit(final))
        if score is not None:
            conn.execute(
                """UPDATE CallEvaluations SET qa_score=?, overall_status=?,grading_status=?,
                   pass_rate_credit=?,
                   review_status=CASE WHEN review_status='needs_review' AND ?!='REVIEW_REQUIRED'
                     THEN 'pending' ELSE review_status END,
                   review_reason=CASE WHEN ?='REVIEW_REQUIRED' THEN review_reason ELSE NULL END,
                   processing_error=CASE WHEN ?='REVIEW_REQUIRED' THEN processing_error ELSE NULL END,
                   calibration_routing_error=CASE WHEN ?='REVIEW_REQUIRED' THEN calibration_routing_error ELSE NULL END
                   WHERE evaluation_id=?""",
                (score, final, final, credit, final, final, final, final, row["evaluation_id"]),
            )
        else:
            conn.execute(
                """UPDATE CallEvaluations SET qa_score=NULL, overall_status=?,grading_status=?,
                   pass_rate_credit=? WHERE evaluation_id=?""",
                (final, final, credit, row["evaluation_id"]),
            )
    return {"inspected": len(rows), "changed": changed}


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
        "automated_score": "REAL",
        "automated_result": "TEXT",
        "final_result": "TEXT",
        "review_required": "INTEGER NOT NULL DEFAULT 0",
        "reviewed": "INTEGER NOT NULL DEFAULT 0",
        "decision_source": "TEXT NOT NULL DEFAULT 'automatic'",
        "source_dialer": "TEXT",
        "campaign_id": "TEXT",
        "list_id": "TEXT",
        "selected_calibration": "TEXT",
        "calibration_selection_method": "TEXT",
        "calibration_key": "TEXT",
        "calibration_selection_reason": "TEXT",
        "calibration_routing_error": "TEXT",
        "recording_id": "TEXT",
        "disposition": "TEXT",
        "transcript_status": "TEXT",
        "transcript_length": "INTEGER",
        "grading_status": "TEXT",
        "review_reason": "TEXT",
        "processing_error": "TEXT",
        "is_gradable": "INTEGER",
        "non_gradable_reason_code": "TEXT",
        "non_gradable_reason_detail": "TEXT",
        "audio_format": "TEXT",
        "audio_duration_seconds": "REAL",
        "audio_validation_status": "TEXT",
        "transcript_word_count": "INTEGER",
        "grading_version": "TEXT",
        "regraded_at": "TEXT",
        "regrade_status": "TEXT",
        "regrade_error": "TEXT",
        "agent_correlation_status": "TEXT",
        "agent_correlation_method": "TEXT",
        "agent_correlation_reason": "TEXT",
        "agent_correlated_at": "TEXT",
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
    review_columns = {row[1] for row in conn.execute("PRAGMA table_info(EvaluationReviews)")}
    for name, definition in {
        "previous_result": "TEXT", "new_result": "TEXT",
        "decision_source": "TEXT NOT NULL DEFAULT 'manual'", "request_fingerprint": "TEXT",
        "reviewer_identity_verified": "INTEGER NOT NULL DEFAULT 1",
        "reviewer_identity_source": "TEXT", "review_auth_mode": "TEXT",
        "request_metadata_json": "TEXT",
    }.items():
        if name not in review_columns:
            conn.execute(f"ALTER TABLE EvaluationReviews ADD COLUMN {name} {definition}")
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
                lead_id,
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
                raw_disposition,
                canonical_disposition,
                disposition_description,
                disposition_resolution_status,
                disposition_source_table,
                disposition_source_call_id,
                discovered_at,
                updated_at
            )
            VALUES (
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                source,
                remote_path,
                filename,
                metadata.get("source_call_id"),
                metadata.get("record_id"),
                metadata.get("agent_username"),
                metadata.get("lead_id"),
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
                metadata.get("raw_disposition"),
                metadata.get("canonical_disposition"),
                metadata.get("disposition_description"),
                metadata.get("disposition_resolution_status"),
                metadata.get("disposition_source_table"),
                metadata.get("disposition_source_call_id"),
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
                lead_id = ?,
                parent_call_id = ?,
                segment_number = ?,
                total_segments = ?,
                recording_scope = ?,
                raw_disposition = ?,
                canonical_disposition = ?,
                disposition_description = ?,
                disposition_resolution_status = ?,
                disposition_source_table = ?,
                disposition_source_call_id = ?,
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
                metadata.get("lead_id"),
                metadata.get("parent_call_id"),
                segment_number,
                total_segments,
                metadata.get("recording_scope"),
                metadata.get("raw_disposition"),
                metadata.get("canonical_disposition"),
                metadata.get("disposition_description"),
                metadata.get("disposition_resolution_status"),
                metadata.get("disposition_source_table"),
                metadata.get("disposition_source_call_id"),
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
    """Persist upload metadata and enqueue each upload identity at most once."""
    now = utc_now()
    metadata = dict(metadata or {})
    parent_call_id = metadata.get("parent_call_id")
    source_call_id = metadata.get("source_call_id") or queue_id

    def optional_integer(key, minimum):
        value = metadata.get(key)
        if value in (None, ""):
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{key} must be an integer") from exc
        if parsed < minimum:
            raise ValueError(f"{key} must be at least {minimum}")
        return parsed

    segment_number = optional_integer("segment_number", 0)
    total_segments = optional_integer("total_segments", 1)
    metadata.update({
        "parent_call_id": parent_call_id,
        "source_call_id": source_call_id,
        "segment_number": segment_number,
        "total_segments": total_segments,
    })
    # Treat an explicit parent as a conversation identifier, not a group FK.
    # Group assignment still computes and persists the actual group ID.
    if parent_call_id and not any(
        metadata.get(key)
        for key in ("linkedid", "interaction_id", "session_id", "conversation_id")
    ):
        metadata["conversation_id"] = str(parent_call_id)

    conn.execute(
        """INSERT INTO IngestedRecordings
           (source, remote_path, filename, source_call_id, record_id,
            agent_username, source_linkedid, source_interaction_id,
            source_session_id, source_uniqueid, source_conversation_id,
            parent_call_id, segment_number, total_segments, recording_scope,
            loan_type_hint, call_started_at, lead_phone,
            remote_size, remote_modified_at, stable_observations, checksum_sha256,
            local_path, status, metadata_json, discovered_at, updated_at)
           VALUES (
               'dashboard_upload', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
               ?, ?, ?, ?, ?, ?, ?, ?, ?, 2, ?, ?, 'queued', ?, ?, ?
           )
           ON CONFLICT(source, remote_path) DO NOTHING""",
        (
            f"upload://{queue_id}", filename, source_call_id,
            metadata.get("record_id"), metadata.get("agent_username"),
            metadata.get("linkedid"), metadata.get("interaction_id"),
            metadata.get("session_id"), metadata.get("uniqueid"),
            metadata.get("conversation_id"), parent_call_id,
            segment_number, total_segments, metadata.get("recording_scope"),
            metadata.get("loan_hint"), metadata.get("call_started_at"),
            metadata.get("lead_phone"), size,
            int(datetime.now(timezone.utc).timestamp()), checksum,
            str(local_path), json.dumps(metadata), now, now,
        ),
    )
    conn.commit()


ALLOWED_STATUSES = {
    "discovered", "queued", "downloading", "transcribing", "grading",
    "completed", "failed",
    # Accepted while older rows/connectors are migrated.
    "downloaded", "download_failed", "processing", "process_failed",
    "excluded_non_xfer", "disposition_unresolved",
}


def update_ingestion_status(
    conn,
    ingestion_id,
    status,
    *,
    checksum=None,
    local_path=None,
    error=None,
    processing_token: str | None = None,
) -> bool:
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid ingestion status: {status}")

    ownership_condition: str
    ownership_parameters: tuple

    if processing_token is None:
        ownership_condition = "processing_token IS NULL"
        ownership_parameters = ()
    elif processing_token:
        ownership_condition = "processing_token=?"
        ownership_parameters = (processing_token,)
    else:
        return False

    cursor = conn.execute(
        """UPDATE IngestedRecordings
           SET status=?,
               checksum_sha256=COALESCE(?, checksum_sha256),
               local_path=COALESCE(?, local_path),
               last_error=?,
               attempts=COALESCE(attempts, 0)
                   + CASE WHEN ? IN ('downloading','transcribing','processing')
                          THEN 1 ELSE 0 END,
               download_attempts=COALESCE(download_attempts, 0)
                   + CASE WHEN ?='downloading' THEN 1 ELSE 0 END,
               processing_attempts=COALESCE(processing_attempts, 0)
                   + CASE WHEN ? IN ('transcribing','processing')
                          THEN 1 ELSE 0 END,
               processing_token=CASE
                   WHEN ? IN ('transcribing','processing')
                   THEN processing_token
                   ELSE NULL
               END,
               next_attempt_at=NULL,
               updated_at=?
           WHERE ingestion_id=? AND """ + ownership_condition,
        (
            status,
            checksum,
            local_path,
            error,
            status,
            status,
            status,
            status,
            utc_now(),
            ingestion_id,
        ) + ownership_parameters,
    )

    updated: bool = cursor.rowcount == 1

    if updated:
        conn.commit()
    else:
        conn.rollback()

    return updated


def recover_stale_processing(conn, stale_minutes: int):
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat()
    cursor = conn.execute(
        """UPDATE IngestedRecordings SET status='queued',
           transcription_status='retryable_failed',
           processing_token=NULL,
           last_error='Worker lease expired; returned to queue',
           processing_attempts=CASE WHEN processing_attempts > 0 THEN processing_attempts-1 ELSE 0 END,
           next_attempt_at=?, updated_at=?
           WHERE status IN ('transcribing','processing') AND updated_at < ?""",
        (utc_now(), utc_now(), cutoff),
    )
    conn.commit()
    return cursor.rowcount


def claim_ingestion_batch(conn, limit: int, max_attempts: int):
    """Atomically claim work and return its ownership token."""

    if limit <= 0 or max_attempts <= 0:
        return []

    try:
        if conn.backend == "postgres":
            conn.execute("BEGIN")
            lock: str = " FOR UPDATE SKIP LOCKED"
        else:
            conn.execute("BEGIN IMMEDIATE")
            lock = ""

        now: str = utc_now()

        rows = conn.execute(
            """SELECT * FROM IngestedRecordings
               WHERE status IN ('queued', 'failed', 'downloaded', 'process_failed')
                 AND COALESCE(processing_attempts, 0) < ?
                 AND COALESCE(transcription_status, '')
                     NOT IN ('completed', 'permanent_failed')
                 AND local_path IS NOT NULL
                 AND TRIM(local_path) <> ''
                 AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
               ORDER BY call_started_at DESC NULLS LAST, discovered_at DESC
               LIMIT ?""" + lock,
            (max_attempts, now, limit),
        ).fetchall()

        claimed_rows: list = []

        for row in rows:
            processing_token: str = uuid4().hex

            claimed_row = conn.execute(
                """UPDATE IngestedRecordings
                   SET status='transcribing',
                       transcription_status='processing',
                       processing_token=?,
                       processing_attempts=COALESCE(processing_attempts, 0)+1,
                       attempts=COALESCE(attempts, 0)+1,
                       last_error=NULL,
                       next_attempt_at=NULL,
                       updated_at=?
                   WHERE ingestion_id=?
                   RETURNING *""",
                (
                    processing_token,
                    now,
                    row["ingestion_id"],
                ),
            ).fetchone()

            if claimed_row is None:
                raise RuntimeError(
                    "Claimed recording could not be retrieved"
                )

            claimed_rows.append(claimed_row)

        conn.commit()

        return claimed_rows

    except Exception:
        conn.rollback()
        raise


def refresh_ingestion_heartbeat(conn, ingestion_id: int, processing_token: str) -> bool:
    """Refresh an active worker claim only while its ownership is unchanged."""
    if not processing_token:
        return False
    cursor = conn.execute(
        """UPDATE IngestedRecordings SET updated_at=?
           WHERE ingestion_id=? AND processing_token=?
             AND status IN ('transcribing', 'processing')""",
        (utc_now(), ingestion_id, processing_token),
    )
    conn.commit()
    return cursor.rowcount == 1


def requeue_ingestion(
    conn,
    ingestion_id: int,
    error: str,
    retry_seconds: int,
    *,
    processing_token: str,
) -> bool:
    """Requeue a transient failure only while the worker owns it."""
    if not processing_token:
        return False

    retry_at: str = (
        datetime.now(timezone.utc)
        + timedelta(seconds=retry_seconds)
    ).isoformat()

    cursor = conn.execute(
        """UPDATE IngestedRecordings
           SET status='queued',
               transcription_status='retryable_failed',
               processing_token=NULL,
               processing_attempts=CASE
                   WHEN processing_attempts > 0 THEN processing_attempts-1
                   ELSE 0 END,
               last_error=?,
               next_attempt_at=?,
               updated_at=?
           WHERE ingestion_id=?
             AND processing_token=?
             AND status IN ('transcribing', 'processing')""",
        (
            error[:1000],
            retry_at,
            utc_now(),
            ingestion_id,
            processing_token,
        ),
    )

    is_requeued: bool = cursor.rowcount == 1

    if is_requeued:
        conn.commit()
    else:
        conn.rollback()

    return is_requeued


def save_evaluation(
    conn: DatabaseConnection,
    call_uuid: str,
    metadata: dict,
    transcript: str,
    analysis: dict,
) -> None:
    """Save one evaluation per call/group while retaining existing review rules."""
    call_uuid = str(call_uuid or "").strip()
    if not call_uuid:
        raise ValueError("A nonempty call UUID is required to save an evaluation")
    metadata = dict(metadata or {})
    group_id = str(metadata.get("call_group_id") or "").strip() or None
    metadata["call_group_id"] = group_id
    try:
        if conn.backend == "postgres":
            # Serialize saves sharing the same group identity, even when a
            # caller supplies a different UUID for a previously saved group.
            identity = group_id or call_uuid
            digest = hashlib.sha256(("qa-evaluation:" + identity).encode()).digest()
            lock_id = int.from_bytes(digest[:8], "big", signed=True)
            conn.execute("SELECT pg_advisory_xact_lock(?)", (lock_id,))
        elif not conn.raw.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

        if group_id:
            existing = conn.execute(
                "SELECT call_uuid FROM CallEvaluations WHERE call_group_id=?",
                (group_id,),
            ).fetchone()
            if existing and existing["call_uuid"]:
                call_uuid = existing["call_uuid"]
        existing = conn.execute(
            "SELECT call_group_id FROM CallEvaluations WHERE call_uuid=?",
            (call_uuid,),
        ).fetchone()
        if (existing and existing["call_group_id"] and group_id
                and existing["call_group_id"] != group_id):
            raise ValueError("This call UUID already belongs to a different call group")

        _save_evaluation(conn, call_uuid, metadata, transcript, analysis)
    except Exception:
        conn.rollback()
        raise


def _save_evaluation(
    conn: DatabaseConnection,
    call_uuid: str,
    metadata: dict,
    transcript: str,
    analysis: dict,
) -> None:
    """Save automated grading while preserving existing review decisions."""
    from final_result import determine_final_result, numeric_score, pass_rate_credit
    score: float | None = numeric_score(analysis.get("score"))
    call_type: str = str(analysis.get("call_type") or "").strip().upper()
    criteria: list = analysis.get("criteria") or []
    needs_review: bool = (
        analysis.get("review_required") is True
        or str(analysis.get("overall_status") or "").upper() == "REVIEW_REQUIRED"
        or any(
            isinstance(item, dict)
            and str(item.get("status") or "").strip().lower() == "review_required"
            for item in criteria
        )
        or (score is not None and bool(analysis.get("review_flags")))
    )
    if needs_review:
        score = None

    is_gradable: bool = analysis.get("is_gradable") is not False
    final_status: str = (
        "REVIEW_REQUIRED" if needs_review else determine_final_result(
            score,
            is_hangup=call_type in {"CUSTOMER_HANGUP", "HANGUP_DURING_TRANSFER"},
            is_gradable=is_gradable,
            approved_auto_fail=(
                str(analysis.get("program") or "").upper() == "MAGNOLIA"
                and analysis.get("rubric_version") == "magnolia-green-2026.08-v3"
                and analysis.get("approved_auto_fail") is True
            ),
        )
    )
    analysis["score"] = score
    analysis["overall_status"] = final_status
    analysis["grading_status"] = final_status
    analysis["pass_rate_credit"] = pass_rate_credit(final_status)
    analysis["review_required"] = final_status == "REVIEW_REQUIRED"
    if final_status == "REVIEW_REQUIRED" and not analysis.get("review_reason"):
        review_reason: str = str(
            analysis.get("processing_error")
            or analysis.get("calibration_routing_error")
            or "The grading result is unresolved or its score is missing or invalid."
        )
        analysis["review_reason"] = review_reason

    agent_name: str | None = metadata.get("agent_name") or analysis.get("agent_name")
    # Retained only for schema compatibility; empathy is no longer graded.
    empathy_score: int | None = None
    conn.execute(
        """INSERT INTO CallEvaluations
           (call_uuid, call_group_id, agent_name, agent_id, lead_phone, call_date,
            call_timestamp, duration_seconds, hangup_source, transfer_destination,
            detected_loan_type, category, transcription_text, qa_score,
            qa_feedback, qa_summary, grading_json, conversion_status, empathy_score,
            review_status, rubric_version, model_name, calibration_program,
            overall_status, pass_rate_credit, source_dialer, campaign_id, list_id,
            selected_calibration, calibration_selection_method, calibration_key,
            calibration_selection_reason, calibration_routing_error,
            recording_id, disposition, transcript_status, transcript_length,
            grading_status, review_reason, processing_error, is_gradable,
            non_gradable_reason_code, non_gradable_reason_detail, audio_format,
            audio_duration_seconds, audio_validation_status, transcript_word_count)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(call_uuid) DO UPDATE SET
            call_group_id=COALESCE(excluded.call_group_id, CallEvaluations.call_group_id),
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
            empathy_score=excluded.empathy_score,
            review_status=CASE WHEN CallEvaluations.decision_source='manual'
              OR CallEvaluations.reviewed=1
              OR CallEvaluations.review_status IN ('reviewed','approved')
              THEN CallEvaluations.review_status ELSE excluded.review_status END,
            reviewed_by=CallEvaluations.reviewed_by,
            reviewed_at=CallEvaluations.reviewed_at,
            rubric_version=excluded.rubric_version,
            model_name=excluded.model_name,
            calibration_program=excluded.calibration_program,
            overall_status=CASE WHEN CallEvaluations.decision_source='manual'
              THEN CallEvaluations.overall_status ELSE excluded.overall_status END,
            pass_rate_credit=CASE WHEN CallEvaluations.decision_source='manual'
              THEN CallEvaluations.pass_rate_credit ELSE excluded.pass_rate_credit END,
            source_dialer=excluded.source_dialer,
            campaign_id=excluded.campaign_id,
            list_id=excluded.list_id,
            selected_calibration=excluded.selected_calibration,
            calibration_selection_method=excluded.calibration_selection_method,
            calibration_key=excluded.calibration_key,
            calibration_selection_reason=excluded.calibration_selection_reason,
            calibration_routing_error=excluded.calibration_routing_error,
            recording_id=excluded.recording_id,
            disposition=excluded.disposition,
            transcript_status=excluded.transcript_status,
            transcript_length=excluded.transcript_length,
            grading_status=CASE WHEN CallEvaluations.decision_source='manual'
              THEN CallEvaluations.grading_status ELSE excluded.grading_status END,
            review_reason=CASE WHEN CallEvaluations.decision_source='manual'
              THEN CallEvaluations.review_reason ELSE excluded.review_reason END,
            processing_error=excluded.processing_error,
            is_gradable=excluded.is_gradable,
            non_gradable_reason_code=excluded.non_gradable_reason_code,
            non_gradable_reason_detail=excluded.non_gradable_reason_detail,
            audio_format=excluded.audio_format,
            audio_duration_seconds=excluded.audio_duration_seconds,
            audio_validation_status=excluded.audio_validation_status,
            transcript_word_count=excluded.transcript_word_count""",
        (call_uuid, metadata.get("call_group_id"), agent_name, metadata.get("agent_id"), metadata.get("lead_phone"),
         metadata.get("call_date"), utc_now(), metadata.get("duration"),
         metadata.get("hangup"), metadata.get("transfer_ext"), analysis.get("loan_type"),
         analysis.get("category", "no evaluation"), transcript, analysis.get("score"),
         analysis.get("areas_of_improvement"), analysis.get("summary"),
         json.dumps(analysis), analysis.get("conversion_status", "unknown"), empathy_score,
         "needs_review" if analysis.get("review_required") else "pending",
         analysis.get("rubric_version"), analysis.get("model_name"),
         analysis.get("program"), analysis.get("overall_status"),
         None if analysis.get("pass_rate_credit") is None else int(bool(analysis.get("pass_rate_credit"))),
         analysis.get("source_dialer") or metadata.get("source_dialer"),
         analysis.get("campaign_id") or metadata.get("campaign_id"),
         analysis.get("list_id") or metadata.get("list_id"),
         analysis.get("selected_calibration") or metadata.get("selected_calibration") or analysis.get("program"),
         analysis.get("calibration_selection_method") or metadata.get("calibration_selection_method"),
         analysis.get("calibration_key") or analysis.get("selected_calibration") or metadata.get("selected_calibration") or analysis.get("program"),
         analysis.get("calibration_selection_reason") or metadata.get("calibration_selection_reason"),
         analysis.get("calibration_routing_error") or metadata.get("calibration_routing_error"),
         metadata.get("recording_id") or next(iter(metadata.get("recording_ids") or []), None),
         metadata.get("transfer_status") or metadata.get("disposition"),
         metadata.get("transcript_status") or ("completed" if transcript else "missing"),
         metadata.get("transcript_length") or len(transcript or ""),
         analysis.get("grading_status") or analysis.get("overall_status"),
         analysis.get("review_reason"), analysis.get("processing_error"),
         None if analysis.get("is_gradable") is None else int(bool(analysis.get("is_gradable"))),
         analysis.get("non_gradable_reason_code"), analysis.get("non_gradable_reason_detail"),
         analysis.get("audio_format") or metadata.get("audio_format"),
         analysis.get("audio_duration_seconds", metadata.get("audio_duration_seconds")),
         analysis.get("audio_validation_status") or metadata.get("audio_validation_status"),
         analysis.get("transcript_word_count") or metadata.get("transcript_word_count") or len((transcript or "").split())),
    )
    if analysis.get("grading_version"):
        conn.execute(
            "UPDATE CallEvaluations SET grading_version=? WHERE call_uuid=?",
            (analysis.get("grading_version"), call_uuid),
        )
    conn.execute(
        """UPDATE CallEvaluations SET
           automated_score=?, automated_result=?,
           final_result=CASE WHEN decision_source='manual' THEN final_result ELSE ? END,
           review_required=CASE WHEN decision_source='manual' THEN review_required ELSE ? END,
           reviewed=CASE WHEN decision_source='manual' THEN reviewed ELSE 0 END,
           decision_source=COALESCE(decision_source,'automatic')
           WHERE call_uuid=?""",
        (score, final_status, final_status, int(final_status == "REVIEW_REQUIRED"), call_uuid),
    )
    conn.execute(
        """UPDATE CallEvaluations SET agent_correlation_status=?,
           agent_correlation_method=?,agent_correlation_reason=?,agent_correlated_at=?
           WHERE call_uuid=?""",
        (
            metadata.get("agent_correlation_status") or (
                "RESOLVED" if agent_name else "PENDING"
            ),
            metadata.get("agent_correlation_method"),
            metadata.get("agent_correlation_reason") or (
                "source_metadata_propagated" if agent_name else "awaiting_source_metadata"
            ),
            utc_now() if agent_name else None,
            call_uuid,
        ),
    )





def submit_review(conn, evaluation_id, reviewer, decision, reason, audit_context=None):
    """Atomically save a manual final decision while preserving automated grading."""
    reviewer, reason = str(reviewer or "").strip(), str(reason or "").strip()
    decision = str(decision or "").strip().upper()
    if not reviewer:
        raise ValueError("Authenticated reviewer is required.")
    if decision not in {"PASS", "FAIL"}:
        raise ValueError("Decision must be PASS or FAIL.")
    if len(reason) < 3:
        raise ValueError("A review reason of at least three characters is required.")
    audit_context = dict(audit_context or {})
    identity_verified = bool(audit_context.get("identity_verified", True))
    identity_source = str(audit_context.get("identity_source") or (
        "authenticated_session" if identity_verified else "entered_unverified"
    ))
    auth_mode = str(audit_context.get("auth_mode") or "authenticated")
    request_metadata = {
        "client_host": audit_context.get("client_host"),
        "user_agent": audit_context.get("user_agent"),
    }
    try:
        row = conn.execute(
            """SELECT e.qa_score,e.automated_score,e.automated_result,e.final_result,
                      e.overall_status,e.review_status,e.review_required,e.reviewed,
                      e.reviewed_by,e.review_reason,e.decision_source,
                      EXISTS(SELECT 1 FROM IngestedRecordings r WHERE r.call_group_id=e.call_group_id
                        AND UPPER(COALESCE(r.raw_disposition,''))='XFER') AS is_xfer
               FROM CallEvaluations e WHERE e.evaluation_id=?""",
            (evaluation_id,),
        ).fetchone()
        if row is None:
            raise LookupError("Evaluation not found.")
        if not bool(row["is_xfer"]):
            raise ValueError("Only eligible XFER evaluations can receive a manual QA decision.")
        already_same = (
            row["decision_source"] == "manual" and row["final_result"] == decision
            and row["reviewed_by"] == reviewer and row["review_reason"] == reason
        )
        if already_same:
            return {"status": "already_recorded", "evaluation_id": evaluation_id, "final_result": decision}
        requires_review = (
            bool(row["review_required"]) or row["review_status"] == "needs_review"
            or row["overall_status"] == "REVIEW_REQUIRED" or row["decision_source"] == "manual"
        )
        if not requires_review:
            raise ValueError("This evaluation does not require manual review.")
        previous_result = row["final_result"] or row["overall_status"]
        now = utc_now()
        fingerprint = hashlib.sha256(
            f"{evaluation_id}|{reviewer}|{decision}|{reason}|{auth_mode}".encode("utf-8")
        ).hexdigest()
        conn.execute(
            """UPDATE CallEvaluations SET overall_status=?,final_result=?,grading_status=?,
               pass_rate_credit=?,review_status='reviewed',review_required=0,reviewed=1,
               reviewed_by=?,reviewed_at=?,review_reason=?,decision_source='manual'
               WHERE evaluation_id=?""",
            (decision, decision, decision, int(decision == "PASS"), reviewer, now, reason, evaluation_id),
        )
        conn.execute(
            """INSERT INTO EvaluationReviews
               (evaluation_id,reviewer,action,previous_score,new_score,notes,created_at,
                previous_result,new_result,decision_source,request_fingerprint,
                reviewer_identity_verified,reviewer_identity_source,review_auth_mode,request_metadata_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (evaluation_id, reviewer, decision, row["qa_score"], row["qa_score"], reason, now,
             previous_result, decision, "manual", fingerprint, int(identity_verified),
             identity_source, auth_mode, json.dumps(request_metadata, sort_keys=True)),
        )
        conn.commit()
        return {"status": "recorded", "evaluation_id": evaluation_id, "final_result": decision}
    except Exception:
        conn.rollback()
        raise


def fetch_rows(sql: str, params=()):
    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) if isinstance(row, sqlite3.Row) else row.as_dict() for row in rows]
    finally:
        conn.close()


# -- indentation fixed
def save_token_cost(usage, rates) -> Decimal:
    """Persist token usage once per request."""
    cost = (
                   Decimal(usage.uncached_input_tokens) * rates.uncached_input
                   + Decimal(usage.cached_input_tokens) * rates.cached_input
                   + Decimal(usage.output_tokens) * rates.output
           ) / Decimal("1000000")

    conn = get_connection()

    try:
        values = (
            usage.request_id,
            usage.call_id,
            usage.provider,
            usage.model,
            usage.uncached_input_tokens,
            usage.cached_input_tokens,
            usage.output_tokens,
            str(rates.uncached_input),
            str(rates.cached_input),
            str(rates.output),
            str(cost),
            usage.recorded_at.isoformat(),
        )

        conn.execute(
            """
            INSERT INTO TokenCostRecords (
                request_id, call_id, provider, model,
                uncached_input_tokens, cached_input_tokens,
                output_tokens, uncached_input_rate,
                cached_input_rate, output_rate,
                request_cost, recorded_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(request_id) DO NOTHING
            """,
            values,
        )

        row = conn.execute(
            "SELECT * FROM TokenCostRecords WHERE request_id=?",
            (usage.request_id,),
        ).fetchone()

        if (
                row["call_id"] != usage.call_id
                or row["provider"] != usage.provider
                or row["model"] != usage.model
                or row["uncached_input_tokens"] != usage.uncached_input_tokens
                or row["cached_input_tokens"] != usage.cached_input_tokens
                or row["output_tokens"] != usage.output_tokens
                or row["uncached_input_rate"] != str(rates.uncached_input)
                or row["cached_input_rate"] != str(rates.cached_input)
                or row["output_rate"] != str(rates.output)
                or row["request_cost"] != str(cost)
                or row["recorded_at"] != usage.recorded_at.isoformat()
        ):
            raise ValueError("Request ID already has different cost data")

        conn.commit()
        return cost

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def get_token_cost_summary() -> dict:
    """Return recorded token usage and spending."""
    rows = fetch_rows(
        """
        SELECT provider, request_cost,
               uncached_input_tokens,
               cached_input_tokens,
               output_tokens
        FROM TokenCostRecords
        """
    )

    total_cost = Decimal("0")
    provider_costs = {}
    input_tokens = 0
    cached_tokens = 0
    output_tokens = 0

    for row in rows:
        cost = Decimal(row["request_cost"])
        total_cost += cost

        provider = row["provider"]
        provider_costs[provider] = (
                provider_costs.get(provider, Decimal("0")) + cost
        )

        input_tokens += row["uncached_input_tokens"]
        cached_tokens += row["cached_input_tokens"]
        output_tokens += row["output_tokens"]

    return {
        "total_cost": str(total_cost),
        "request_count": len(rows),
        "uncached_input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "by_provider": {
            provider: str(cost)
            for provider, cost in provider_costs.items()
        },
    }

def save_worker_metrics_snapshot(
    worker_id: str,
    snapshot: dict,
) -> None:
    """Persist the latest metrics for one worker process."""
    conn = get_connection()

    try:
        conn.execute(
            """
            INSERT INTO WorkerMetricsSnapshots
                (worker_id, snapshot_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(worker_id) DO UPDATE SET
                snapshot_json=excluded.snapshot_json,
                updated_at=excluded.updated_at
            """,
            (
                worker_id,
                json.dumps(snapshot),
                utc_now(),
            ),
        )
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def fetch_worker_metrics_snapshots() -> list[dict]:
    """Retrieve persisted metrics for the API dashboard."""
    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT worker_id, snapshot_json, updated_at
            FROM WorkerMetricsSnapshots
            ORDER BY updated_at DESC
            """
        ).fetchall()

        return [
            {
                "worker_id": row["worker_id"],
                "metrics": json.loads(row["snapshot_json"]),
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    finally:
        conn.close()

