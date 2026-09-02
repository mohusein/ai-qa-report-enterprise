import ingestion_worker
from ingestion.worker import evaluate_routed_call, two_agent_not_applicable_result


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
