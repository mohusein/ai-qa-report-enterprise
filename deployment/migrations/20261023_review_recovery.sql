-- Additive PostgreSQL recovery metadata only. No evaluation or ingestion backfill.
BEGIN;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS budget_usage_json TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS expected_evaluation_sha256 TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS expected_source_sha256 TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS result_evaluation_sha256 TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS next_attempt_at TEXT;

CREATE TABLE IF NOT EXISTS RegradeAttemptHistory (
    attempt_id BIGSERIAL PRIMARY KEY,
    job_id INTEGER NOT NULL, item_id INTEGER NOT NULL, evaluation_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL, lease_token TEXT NOT NULL UNIQUE,
    started_at TEXT NOT NULL, completed_at TEXT NOT NULL,
    outcome TEXT NOT NULL, error_code TEXT, budget_usage_json TEXT NOT NULL,
    elapsed_seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS RegradeRepairHistory (
    repair_id BIGSERIAL PRIMARY KEY,
    job_id INTEGER NOT NULL, item_id INTEGER NOT NULL, evaluation_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL, repair_code TEXT NOT NULL,
    original_error_code TEXT NOT NULL, evaluation_sha256 TEXT NOT NULL,
    source_sha256 TEXT NOT NULL, repair_evidence_json TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(job_id,item_id,attempt_number,repair_code)
);
COMMIT;
