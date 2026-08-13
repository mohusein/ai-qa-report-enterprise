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
    assert result["overall_status"] == "NOT_APPLICABLE"
    assert result["pass_rate_credit"] is None


def test_reliable_non_idr_metadata_routes_before_generic_engine(monkeypatch):
    class Engine:
        def extract_agent_name(self, *_):
            return {"agent_name": "Trogers", "confidence": 35, "evidence": "username fallback"}
        def evaluate_call(self, *_):
            raise AssertionError("generic engine must not run")
    expected = {"program": "MAGNOLIA"}
    monkeypatch.setattr("ingestion.worker.grade_program_call", lambda *_: expected)
    metadata = {
        "database_program": "MAGNOLIA",
        "agent_username": "trogers",
    }
    assert evaluate_routed_call(Engine(), "ambiguous transcript", metadata) is expected
    assert metadata["agent_name"] == "Trogers"


def test_existing_idr_result_is_preserved(monkeypatch):
    expected = {"loan_type": "IDR", "grading_track": "iconic_calibration"}
    class Engine:
        def extract_agent_name(self, *_):
            return {"agent_name": None, "confidence": 0, "evidence": ""}
        def evaluate_call(self, *_):
            return expected
    monkeypatch.setattr(
        "ingestion.worker.grade_program_call",
        lambda *_: (_ for _ in ()).throw(AssertionError("program grader must not run")),
    )
    assert evaluate_routed_call(Engine(), "IDR call transcript", {}) is expected
