import db


def test_rubric_score_uses_only_applicable_criteria():
    assert db.rubric_score({"criteria": [
        {"status": "pass"}, {"status": "partial"}, {"status": "fail"},
        {"status": "not_applicable"},
    ]}) == 50
    assert db.rubric_score({"criteria": []}) is None
import pandas as pd


def test_connection_supports_pandas_queries(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    frame = pd.read_sql_query("SELECT COUNT(*) AS count FROM CallEvaluations", conn)
    conn.close()
    assert frame.loc[0, "count"] == 0


def test_migration_allows_multiple_recordings_for_one_source_call(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "legacy.db"
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE IngestedRecordings (
            ingestion_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL, remote_path TEXT NOT NULL, filename TEXT NOT NULL,
            source_call_id TEXT, record_id TEXT, agent_username TEXT,
            loan_type_hint TEXT, call_started_at TEXT, lead_phone TEXT,
            remote_size INTEGER NOT NULL, remote_modified_at INTEGER NOT NULL,
            stable_observations INTEGER NOT NULL DEFAULT 1, checksum_sha256 TEXT,
            local_path TEXT, status TEXT NOT NULL DEFAULT 'discovered',
            attempts INTEGER NOT NULL DEFAULT 0, download_attempts INTEGER NOT NULL DEFAULT 0,
            processing_attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}', discovered_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, UNIQUE(source, remote_path)
        );
        CREATE UNIQUE INDEX idx_ingestion_source_call
          ON IngestedRecordings(source, source_call_id) WHERE source_call_id IS NOT NULL;
    """)
    raw.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    for suffix in ("one", "two"):
        conn.execute(
            """INSERT INTO IngestedRecordings
               (source,remote_path,filename,source_call_id,remote_size,
                remote_modified_at,discovered_at,updated_at)
               VALUES ('s',?,?, 'shared',1,1,?,?)""",
            (f"/{suffix}", f"{suffix}.mp3", now, now),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM IngestedRecordings").fetchone()[0] == 2
    conn.close()

def test_review_override_creates_audit_record(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(
        conn, "call-1", {"agent_name": "A"}, "Transcript",
        {"score": 80, "loan_type": "VA", "rubric_version": "test", "model_name": "test"},
    )
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_uuid='call-1'"
    ).fetchone()[0]

    db.submit_review(conn, evaluation_id, "Supervisor", "overridden", "Human correction", 72)

    row = conn.execute(
        "SELECT qa_score, review_status FROM CallEvaluations WHERE evaluation_id=?",
        (evaluation_id,),
    ).fetchone()
    audit_count = conn.execute("SELECT COUNT(*) FROM EvaluationReviews").fetchone()[0]
    conn.close()
    assert tuple(row) == (72, "overridden")
    assert audit_count == 1
