import ingestion_worker
from ingestion.worker import evaluate_routed_call, two_agent_not_applicable_result


def test_legacy_worker_uses_the_ingestion_implementation():
    import worker
    import ingestion.worker as implementation

    for name in worker.__all__:
        assert getattr(worker, name) is getattr(implementation, name)


def test_empty_batch_finishes_and_reports_backup_results(tmp_path, monkeypatch):
    """Exercise the batch tail even when there is no transcription work."""
    import db
    import ingestion.worker as worker

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "worker.db")
    # Fresh and existing databases must both receive the ownership column.
    db.init_db()
    captured = {}

    def backup(conn, limit=10):
        # Keep the actual public signature: unexpected keywords must fail.
        captured["limit"] = limit
        captured["conn"] = conn
        assert conn.execute("SELECT COUNT(*) FROM IngestedRecordings").fetchone()[0] == 0
        columns = {row[1] for row in conn.execute("PRAGMA table_info(CallGroups)")}
        assert "grading_token" in columns
        return {"selected": 3, "backed_up": 2, "failed": 1}

    monkeypatch.setattr(worker, "backup_pending_recordings", backup)
    stats = worker.process_downloaded_batch(limit=2)
    assert captured["limit"] == 20
    assert stats["selected"] == 0
    assert stats["groups_graded"] == 0
    assert stats["backups_selected"] == 3
    assert stats["backed_up"] == 2
    assert stats["backups_failed"] == 1


def test_batch_closes_connection_when_backup_fails(monkeypatch):
    import pytest
    import ingestion.worker as worker

    class Connection:
        closed = False

        def close(self):
            self.closed = True

    conn = Connection()
    monkeypatch.setattr(worker, "init_db", lambda: None)
    monkeypatch.setattr(worker, "get_connection", lambda: conn)
    monkeypatch.setattr(worker, "recover_stale_processing", lambda *_: 0)
    monkeypatch.setattr(worker, "recover_stale_grading", lambda *_: 0)
    monkeypatch.setattr(worker, "claim_ingestion_batch", lambda *_: [])
    monkeypatch.setattr(worker, "claim_ready_groups", lambda *_: [])

    def fail_backup(conn, limit=10):
        raise RuntimeError("backup unavailable")

    monkeypatch.setattr(worker, "backup_pending_recordings", fail_backup)
    with pytest.raises(RuntimeError, match="backup unavailable"):
        worker.process_downloaded_batch(limit=1)
    assert conn.closed


def test_recording_heartbeat_is_stopped_when_start_fails(monkeypatch):
    import pytest
    import ingestion.worker as worker

    class Connection:
        closed = False

        def close(self):
            self.closed = True

    class Heartbeat:
        stopped = False

        def __init__(self, *_):
            pass

        def start(self):
            raise RuntimeError("heartbeat unavailable")

        def stop(self):
            Heartbeat.stopped = True

    conn = Connection()
    monkeypatch.setattr(worker, "init_db", lambda: None)
    monkeypatch.setattr(worker, "get_connection", lambda: conn)
    monkeypatch.setattr(worker, "recover_stale_processing", lambda *_: 0)
    monkeypatch.setattr(worker, "recover_stale_grading", lambda *_: 0)
    monkeypatch.setattr(worker, "claim_ingestion_batch", lambda *_: [{}])
    monkeypatch.setattr(worker, "RecordingHeartbeat", Heartbeat)
    with pytest.raises(RuntimeError, match="heartbeat unavailable"):
        worker.process_downloaded_batch(limit=1)
    assert Heartbeat.stopped
    assert conn.closed


def test_postgres_allows_configured_worker_concurrency(monkeypatch):
    monkeypatch.setattr(ingestion_worker, "DATABASE_URL", "postgresql://db/qa")
    assert ingestion_worker.effective_concurrency(3) == 3


def test_sqlite_forces_single_worker(monkeypatch):
    monkeypatch.setattr(ingestion_worker, "DATABASE_URL", "")
    assert ingestion_worker.effective_concurrency(3) == 1


def test_two_agent_result_has_no_score_and_is_not_applicable():
    result = two_agent_not_applicable_result({"two_agent_conversation": True})
    assert result["score"] is None
    assert result["qa_outcome"] == "NOT_GRADABLE"
    assert result["non_gradable_reason"] == "TWO_AGENT_CONVERSATION"
    assert result["grading_track"] == "not_applicable_two_agent"
    assert result["overall_status"] == "NON_GRADABLE"
    assert result["pass_rate_credit"] is None


def test_reliable_program_metadata_routes_before_generic_engine(monkeypatch):
    class Engine:
        def extract_agent_name(self, *_):
            return {"agent_name": "Trogers", "confidence": 35, "evidence": "username fallback"}
        def evaluate_call(self, *_):
            raise AssertionError("generic engine must not run")
    expected = {"program": "MAGNOLIA"}
    monkeypatch.setattr("ingestion.worker.grade_program_call", lambda *_, **__: expected)
    metadata = {
        "database_program": "MAGNOLIA",
        "agent_username": "trogers",
    }
    assert evaluate_routed_call(Engine(), "ambiguous transcript", metadata) is expected
    assert metadata["agent_name"] == "Trogers"


def test_green_worker_forces_magnolia_before_transcript_classification(monkeypatch):
    captured = {}
    class Engine:
        def extract_agent_name(self, *_): return {}
    def grade(transcript, metadata, forced_program=None):
        captured.update(metadata)
        captured["forced_program"] = forced_program
        return {"program": forced_program}
    monkeypatch.setattr("ingestion.worker.grade_program_call", grade)
    result = evaluate_routed_call(Engine(), "ambiguous mortgage and debt words", {
        "vicidial_system": "vicidial_green", "campaign_id": "MOR",
    })
    assert result["program"] == "MAGNOLIA"
    assert captured["forced_program"] == "MAGNOLIA"
    assert captured["calibration_selection_method"] == "DIALER_CAMPAIGN"


def test_unmapped_route_never_reaches_grader(monkeypatch):
    class Engine:
        def extract_agent_name(self, *_): return {}
    monkeypatch.setattr("ingestion.worker.select_calibration", lambda *_: {
        "selected_calibration": None,
        "calibration_key": None,
        "calibration_selection_method": "UNMAPPED",
        "calibration_selection_reason": "No verified route",
        "calibration_routing_error": "No verified route",
    })
    monkeypatch.setattr("ingestion.worker.grade_program_call", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("grader called")))
    result = evaluate_routed_call(Engine(), "transcript", {"source_dialer": "unknown"})
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["calibration_selection_method"] == "UNMAPPED"


def test_pending_route_never_reaches_grader(monkeypatch):
    class Engine:
        def extract_agent_name(self, *_): return {}
    monkeypatch.setattr("ingestion.worker.grade_program_call", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("grader called")))
    result = evaluate_routed_call(Engine(), "transcript", {"source_dialer": "green"})
    assert result["selected_calibration"] is None
    assert result["script_resolution_status"] == "pending_script_resolution"
