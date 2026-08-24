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
    assert captured["calibration_selection_method"] == "source_dialer_plus_campaign"
