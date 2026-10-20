"""Local-only, deterministic fixture API for testing Transfer QA UI events."""
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from api.transfer_workspace import create_transfer_workspace_router

app = FastAPI(title="Transfer QA fixture preview — no production connection")
TEXT = "[00:00] Agent: This is Alex on a recorded line.\n[00:05] Customer: I want to discuss my VA loan options.\n[00:12] Agent: With your permission, I will connect you to the loan specialist.\n[00:20] Customer: Yes, please.\n[00:28] Specialist: Hello, I am the loan specialist.\n[00:33] Agent: The customer is here to discuss VA options.\n[00:40] Customer: Hello."
CALLS = [
    {"evaluation_id": 101, "lead_id": "TEST-1001", "agent_name": "Alex (sample)", "call_uuid": "sample-va-transfer", "campaign_id": "VA sample", "selected_calibration": "VA", "call_date": "2026-10-20", "call_timestamp": "2026-10-20", "overall_status": "REVIEW_REQUIRED", "review_status": "needs_review", "recordings": [], "qa_summary": "Sample call awaiting review."},
    {"evaluation_id": 102, "lead_id": "TEST-1002", "agent_name": "Jordan (sample)", "call_uuid": "sample-missing-transcript", "campaign_id": "VA sample", "call_date": "2026-10-20", "call_timestamp": "2026-10-20", "overall_status": "REVIEW_REQUIRED", "review_status": "needs_review", "recordings": []},
]


def load(evaluation_id):
    if evaluation_id == 102:
        raise HTTPException(409, "A complete timestamped transcript is required. Transcribe this call first.")
    if evaluation_id != 101:
        raise HTTPException(404, "Evaluation not found")
    return TEXT, {"timestamp_segments": [{"text": TEXT, "start_seconds": 0, "end_seconds": 40}]}


def fixture_grade(text, metadata):
    return {"overall_status": "REVIEW_REQUIRED", "score": None, "rubric_version": "fixture-only",
            "summary": "Sample result for testing the grading display. No model has graded this call.",
            "review_reason": "This is synthetic test data; verify real model output in an isolated QA environment.",
            "criteria": [{"key": "sample_transfer", "name": "Sample transfer evidence", "status": "REVIEW_REQUIRED", "reason": "A specialist joins at 00:28; fixture data does not establish a rubric grade.", "evidence": [{"timestamp": "00:28", "excerpt": "Hello, I am the loan specialist."}]}]}


app.include_router(create_transfer_workspace_router(lambda: "fixture-reviewer", lambda: "fixture-reviewer",
    loader=load, summarizer=lambda text: "Sample summary: Alex introduces the recorded line, obtains permission, and connects the customer to a VA loan specialist. This is fixture output, not an AI-generated result.", grader=fixture_grade))


@app.get("/api/v1/calls")
def calls(q: str = "", offset: int = 0, limit: int = 25, raw_disposition: str = ""):
    matches = [call for call in CALLS if q.lower() in str(call).lower()]
    return {"items": matches[offset:offset + limit], "total": len(matches)}


@app.get("/api/v1/evaluations/{evaluation_id}")
def detail(evaluation_id: int):
    for call in CALLS:
        if call["evaluation_id"] == evaluation_id:
            return call
    raise HTTPException(404, "Evaluation not found")


@app.get("/api/v1/evaluations/{evaluation_id}/transcript")
def transcript(evaluation_id: int):
    return PlainTextResponse(load(evaluation_id)[0])


@app.get("/api/v1/transfer-qa")
def report():
    return {"summary": {"finalized": 0, "pass_count": 0, "fail_count": 0, "total_candidates": 2, "confirmed_xfer": 2, "blocked": 2}, "contract": {"approved": False}, "decisions": [], "blockers": []}
