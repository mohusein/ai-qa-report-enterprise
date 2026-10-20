import json

import engine
from engine import (
    QAEngine, completed_transfer_evidence,
    standard_transfer_scoring,
)
from rubric import CRITERIA


class DummyResponse:
    def __init__(self, content):
        message = type("Message", (), {"content": content})
        self.choices = [type("Choice", (), {"message": message})]


class DummyCompletions:
    @staticmethod
    def create(*args, **kwargs):
        criteria = [
            {
                "key": item.key,
                "status": "pass",
                "evidence": "Hello, I'm Jordan with Consumer Relief Group.",
                "rationale": "Requirement observed.",
            }
            for item in CRITERIA
        ]
        return DummyResponse(json.dumps({
            "loan_type": "Mortgage",
            "agent_name": "Jordan",
            "agent_name_confidence": 95,
            "agent_name_evidence": "I'm Jordan",
            "agent_company": "Consumer Relief Group",
            "agent_company_evidence": "I'm Jordan with Consumer Relief Group",
            "agent_speaker": "Speaker 0",
            "confidence": 95,
            "category": "cold call",
            "summary": "Complete call.",
            "areas_of_improvement": "None.",
            "detected_issue": "None",
            "conversion_status": "converted",
            "conversion_evidence": "I want lower monthly payments",
            "reasoning": "Rubric requirements were observed.",
            "criteria": criteria,
            "client_profile": {
                "name": {
                    "value": "Jane Smith",
                    "evidence": "My name is Jane Smith",
                    "confidence": 95,
                },
                "financial_amounts": [{
                    "amount_text": "$25,000",
                    "normalized_amount": 25000,
                    "category": "total debt",
                    "creditor": "",
                    "qualifier": "about",
                    "debt_timeframe": "current_delinquent",
                    "evidence": "I currently owe about $25,000",
                }],
                "life_context": {
                    "summary": "Hours were reduced and the client wants lower payments.",
                    "circumstances": [{
                        "type": "income reduction",
                        "detail": "Work hours were reduced.",
                        "timeframe": "current",
                        "evidence": "My hours were cut",
                    }],
                    "goals": [{
                        "goal": "Lower monthly payments.",
                        "evidence": "I want lower monthly payments",
                    }],
                },
            },
        }))


class DummyAI:
    chat = type("Chat", (), {"completions": DummyCompletions()})


def test_evaluate_call_uses_deterministic_rubric(monkeypatch):
    monkeypatch.setattr(engine, "ai_client", DummyAI())
    transcript = (
        "Speaker 0: Hello, I'm Jordan with Consumer Relief Group. This call is about a mortgage. "
        "Speaker 1: My name is Jane Smith. I currently owe about $25,000. "
        "My hours were cut and I want lower monthly payments."
    )
    result = QAEngine().evaluate_call(
        transcript,
        {"duration": 120, "hangup": "Customer", "transfer_ext": "Mortgage"},
    )

    assert result["score"] is None
    assert result["review_required"] is True
    assert result["loan_type"] == "Mortgage"
    assert result["agent_name"] == "Jordan"
    assert result["calibration_eligible"] is False
    assert result["rubric_version"]
    assert {item["key"] for item in result["criteria"]} == {
        "transfer_completed", "program_overview"
    }
    assert result["client_profile"]["name"]["value"] == "Jane Smith"
    assert result["client_profile"]["financial_amounts"][0]["normalized_amount"] == 25000
    assert result["client_profile"]["financial_amounts"][0]["debt_timeframe"] == "current_delinquent"
    assert result["client_profile"]["life_context"]["circumstances"][0]["type"] == "income reduction"
    assert result["conversion_status"] == "converted"


def test_standard_grade_uses_transfer_and_program_equally():
    scoring = {
        "criteria": [
            {
                "key": "program_overview", "status": "pass",
                "evidence_verified": True, "evidence": "program evidence",
            },
        ]
    }
    result = standard_transfer_scoring(
        scoring, True, "I will transfer you now", "Agent: I will transfer you now"
    )
    assert result["score"] == 100
    assert [item["status"] for item in result["criteria"]] == ["pass", "pass"]


def test_explicit_agent_handoff_is_verified_when_completion_is_confirmed():
    transcript = (
        "Agent: Hey, I got a client for you, her phone number is 801-557-4782. "
        "Agent: Let me introduce you to her."
    )
    evidence = completed_transfer_evidence(transcript)
    assert evidence in transcript
    scoring = {"criteria": [{
        "key": "program_overview", "status": "fail",
        "evidence_verified": False, "evidence": "",
    }]}
    result = standard_transfer_scoring(scoring, True, evidence, transcript)
    assert result["criteria"][0]["status"] == "pass"
    assert result["criteria"][0]["evidence"] == evidence


def test_proposed_transfer_alone_is_not_completed_transfer():
    assert completed_transfer_evidence("Agent: I am going to transfer you now.") == ""


def test_verified_transfer_and_program_evidence_produce_numeric_grade(monkeypatch):
    original = DummyCompletions.create
    def create(*args, **kwargs):
        payload = json.loads(original(*args, **kwargs).choices[0].message.content)
        payload.update(transfer_completed=True, transfer_evidence="The specialist is on the line")
        return DummyResponse(json.dumps(payload))
    monkeypatch.setattr(DummyCompletions, "create", staticmethod(create))
    monkeypatch.setattr(engine, "ai_client", DummyAI())
    result = QAEngine().evaluate_call(
        "Hello, I'm Jordan with Consumer Relief Group. The specialist is on the line.",
        {"duration": 120, "timestamp_segments": [{"start": 0, "end": 15, "speaker": "Agent", "text": "Hello, I'm Jordan with Consumer Relief Group. The specialist is on the line."}]},
    )
    assert result["score"] == 100, result
    assert all(c["evidence_verified"] for c in result["criteria"])
