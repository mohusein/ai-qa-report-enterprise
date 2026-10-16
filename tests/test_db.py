import db
from final_result import FAIL, PASS


def test_rubric_score_uses_only_applicable_criteria():
    assert db.rubric_score({"criteria": [
        {"status": "pass"}, {"status": "partial"}, {"status": "fail"},
        {"status": "not_applicable"},
    ]}) == 50
    assert db.rubric_score({"criteria": []}) is None


def test_rubric_score_does_not_invent_score_for_unresolved_evidence():
    assert db.rubric_score({"criteria": [
        {"status": "pass"}, {"status": "review_required"},
    ]}) is None


def test_routing_audit_fields_are_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "routing.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(conn, "route-call", {"call_group_id": "group-1"}, "transcript", {
        "program": "DEBT", "selected_calibration": "DEBT",
        "source_dialer": "vicidial_blue", "campaign_id": "DEBT", "list_id": "42",
        "calibration_selection_method": "source_dialer_plus_campaign",
        "calibration_routing_error": None, "overall_status": "PASS", "score": 100,
    })
    row = conn.execute(
        "SELECT source_dialer,campaign_id,list_id,selected_calibration,"
        "calibration_selection_method,calibration_routing_error "
        "FROM CallEvaluations WHERE call_uuid='route-call'"
    ).fetchone()
    conn.close()
    assert tuple(row) == (
        "vicidial_blue", "DEBT", "42", "DEBT",
        "source_dialer_plus_campaign", None,
    )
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


def test_disposition_backfill_is_idempotent_and_preserves_raw_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "dispositions.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source,remote_path,filename,remote_size,remote_modified_at,metadata_json,
            discovered_at,updated_at) VALUES (?,?,?,?,?,?,?,?)""",
        ("vicidial_green", "test://1", "one.mp3", 1, 1,
         '{"raw_disposition":"NDNC","disposition_source_table":"vicidial_log","disposition_source_call_id":"1","original_description":"Do not call"}', now, now),
    )
    conn.commit()
    first = db._backfill_dispositions(conn)
    second = db._backfill_dispositions(conn)
    row = conn.execute(
        "SELECT raw_disposition,canonical_disposition,metadata_json FROM IngestedRecordings"
    ).fetchone()
    conn.close()
    assert first == {"inspected": 1, "changed": 1, "skipped_unverified": 0}
    assert second == {"inspected": 0, "changed": 0, "skipped_unverified": 0}
    assert row["raw_disposition"] == "NDNC"
    assert row["canonical_disposition"] == "DNC"
    assert '"original_description":"Do not call"' in row["metadata_json"]
def test_manual_review_preserves_automated_score(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(
        conn, "call-1", {"agent_name": "A", "call_group_id": "group-1"}, "Transcript",
        {"score": 80, "loan_type": "VA", "rubric_version": "test", "model_name": "test"},
    )
    now = db.utc_now()
    conn.execute(
        """INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,
           remote_modified_at,raw_disposition,metadata_json,discovered_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        ("test", "remote-1", "call-1.wav", "group-1", 1, 1, "XFER", "{}", now, now),
    )
    conn.execute(
        """UPDATE CallEvaluations SET overall_status='REVIEW_REQUIRED',final_result='REVIEW_REQUIRED',
           review_status='needs_review',review_required=1 WHERE call_uuid='call-1'"""
    )
    conn.commit()
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_uuid='call-1'"
    ).fetchone()[0]

    db.submit_review(conn, evaluation_id, "Supervisor", "FAIL", "Human correction")

    row = conn.execute(
        "SELECT qa_score, automated_score, final_result, review_status FROM CallEvaluations WHERE evaluation_id=?",
        (evaluation_id,),
    ).fetchone()
    audit_count = conn.execute("SELECT COUNT(*) FROM EvaluationReviews").fetchone()[0]
    conn.close()
    assert tuple(row) == (80, 80, "FAIL", "reviewed")
    assert audit_count == 1
def test_database_persists_shared_final_result_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "final-result.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(conn, "score-50", {}, "transcript", {
        "score": 50, "overall_status": "PASS", "critical_failures": [],
    })
    db.save_evaluation(conn, "ai-fail-89", {}, "transcript", {
        "score": "89", "overall_status": "FAIL",
        "critical_failures": [{"criterion_id": "AI_CRITICAL_LABEL"}],
    })
    rows = conn.execute(
        "SELECT call_uuid,overall_status FROM CallEvaluations "
        "WHERE call_uuid IN ('score-50','ai-fail-89') ORDER BY call_uuid"
    ).fetchall()
    conn.close()
    assert {row["call_uuid"]: row["overall_status"] for row in rows} == {
        "ai-fail-89": PASS, "score-50": FAIL,
    }


def test_backfill_corrects_and_audits_historical_inconsistent_record(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "backfill.db")
    db.init_db()
    conn = db.get_connection()
    conn.execute(
        """INSERT INTO CallEvaluations
           (call_uuid,qa_score,overall_status,grading_status,review_status,review_reason)
           VALUES ('old-review-89',89,'REVIEW_REQUIRED','REVIEW_REQUIRED','needs_review','stale')"""
    )
    conn.commit()
    first_report = db._backfill_final_results(conn)
    second_report = db._backfill_final_results(conn)
    row = conn.execute(
        "SELECT overall_status,grading_status,review_status,review_reason "
        "FROM CallEvaluations WHERE call_uuid='old-review-89'"
    ).fetchone()
    audits = conn.execute(
        "SELECT COUNT(*) FROM FinalResultBackfillAudit WHERE migration_version='numeric-score-v2'"
    ).fetchone()[0]
    conn.close()
    assert tuple(row) == ("REVIEW_REQUIRED", "REVIEW_REQUIRED", "needs_review", "stale")
    assert audits == 0
    assert first_report == {"inspected": 1, "changed": 0}
    assert second_report == {"inspected": 1, "changed": 0}
def test_approved_magnolia_auto_fail_is_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "magnolia.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(conn, "mor-auto-fail", {}, "you are qualified", {
        "program": "MAGNOLIA", "call_type": "COMPLETE_CALL", "score": 89,
        "rubric_version": "magnolia-green-2026.08-v3", "approved_auto_fail": True,
        "critical_failures": [{"criterion_id": "MAG-COMPLIANCE-LANGUAGE"}],
    })
    row = conn.execute("SELECT overall_status,qa_score FROM CallEvaluations WHERE call_uuid='mor-auto-fail'").fetchone()
    conn.close()
    assert tuple(row) == ("FAIL", 89.0)
