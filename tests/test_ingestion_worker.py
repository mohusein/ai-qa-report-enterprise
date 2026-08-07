import ingestion_worker
from ingestion.worker import two_agent_not_applicable_result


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
