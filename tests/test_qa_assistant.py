import json

import api.main as api


def sample_rows():
    return [
        {"evaluation_id": 1, "dialer": "vicidial_blue", "campaign": "DEBT", "client": "Debt",
         "client_names": ["Debt"], "team": "A", "agent": "Alex", "lead_id": "10",
         "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED",
         "disposition_resolution_status": "RESOLVED", "overall_status": "PASS", "qa_score": 90,
         "call_date": "2026-09-03", "grading_json": json.dumps({"criteria": [
             {"criterion_id": "q1", "description": "Required disclosure", "status": "fail"}]})},
        {"evaluation_id": 2, "dialer": "vicidial_red", "campaign": "VA", "client": "VA",
         "client_names": ["VA"], "team": "B", "agent": "Blair", "lead_id": "20",
         "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED",
         "disposition_resolution_status": "RESOLVED", "overall_status": "REVIEW_REQUIRED", "qa_score": 70,
         "call_date": "2026-09-04", "grading_json": "{}"},
    ]


def test_assistant_filters_match_dashboard_context(monkeypatch):
    monkeypatch.setattr(api, "_dashboard_rows", sample_rows)
    rows = api._assistant_rows(api.AssistantContext(dialer="vicidial_blue"))
    assert [row["evaluation_id"] for row in rows] == [1]


def test_assistant_uses_controlled_scorecard_tool(monkeypatch):
    monkeypatch.setattr(api, "_dashboard_rows", sample_rows)
    tool, data, sources = api._assistant_tool_result(
        "Show top failing scorecard questions", api.AssistantContext(), "analyst"
    )
    assert tool == "get_top_scorecard_failures"
    assert data["items"][0]["question"] == "Required disclosure"
    assert sources[0]["calls_analyzed"] == 2


def test_assistant_endpoint_returns_real_facts_without_model(monkeypatch):
    monkeypatch.setattr(api, "_dashboard_rows", sample_rows)
    monkeypatch.setattr(api, "OPENAI_API_KEY", "")
    result = api.assistant_chat(
        api.AssistantChatRequest(question="Summarize current QA performance"), "analyst"
    )
    assert "2 eligible calls" in result["answer"]
    assert "50.0%" in result["answer"]
    assert result["tool"] == "get_overview_metrics"


def test_transcript_is_redacted_and_capped(monkeypatch):
    monkeypatch.setattr(api, "QA_ASSISTANT_MAX_TRANSCRIPT_CHARS", 100)
    text = "Call 602-555-1212, email person@example.com, SSN 123-45-6789. " + "x" * 200
    redacted = api._redact_transcript(text)
    assert "602-555-1212" not in redacted
    assert "person@example.com" not in redacted
    assert "123-45-6789" not in redacted
    assert len(redacted) == 100


def test_anonymous_call_summary_does_not_request_transcript(monkeypatch):
    monkeypatch.setattr(api, "_dashboard_rows", sample_rows)
    captured = {}
    def details(evaluation_id, include_transcript):
        captured["include"] = include_transcript
        return {"evaluation_id": evaluation_id, "criteria": [], "overall_status": "PASS", "qa_score": 90}
    monkeypatch.setattr(api, "_assistant_call_details", details)
    tool, _, _ = api._assistant_tool_result(
        "Summarize this call", api.AssistantContext(evaluation_id=1), "anonymous"
    )
    assert tool == "get_evaluation_details"
    assert captured["include"] is False


def test_call_lookup_is_parameterized_select(monkeypatch):
    captured = {}
    def rows(sql, params=()):
        captured.update(sql=sql, params=params)
        return [{"evaluation_id": 7, "call_date": "2026-09-04", "agent_name": "A",
                 "source_dialer": "vicidial_blue", "campaign_id": "DEBT",
                 "calibration_program": "DEBT", "qa_score": 88, "overall_status": "PASS",
                 "review_reason": None, "grading_json": "{}", "transcription_text": "hello"}]
    monkeypatch.setattr(api, "fetch_rows", rows)
    api._assistant_call_details(7, False)
    assert captured["sql"].lstrip().upper().startswith("SELECT")
    assert captured["params"] == (7,)
    assert "UPDATE" not in captured["sql"].upper()
