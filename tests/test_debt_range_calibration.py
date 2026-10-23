import json
from types import SimpleNamespace

import pytest

import program_calibration as grading
from calibration_profiles import PROFILES


def metadata(transcript):
    return {
        "database_program": "DEBT", "duration": 300, "audio_usable": True,
        "timestamp_source": "stored_whisper_segments",
        "timestamp_segments": [{"start": 1, "end": 30, "speaker": "Customer", "speaker_role": "customer", "text": transcript},
            dict(text="You're still living in New York, correct?",start=31,end=34,speaker_role='agent',speaker_id='a',recording_id='fixture',ingestion_id=1),
            dict(text='Yes.',start=35,end=36,speaker_role='customer',speaker_id='c',recording_id='fixture',ingestion_id=1)],
    }


def response(*, data_status="pass", data_reason="Debt amount varied", data_evidence=None, other_fail=None):
    criteria = []
    for criterion in PROFILES["DEBT"].criteria:
        status = data_status if criterion.criterion_id == "DEBT_DATA_ACCURACY" else (
            "fail" if criterion.criterion_id == other_fail else "pass"
        )
        criteria.append({
            "criterion_id": criterion.criterion_id,
            "status": status,
            "evidence": data_evidence if criterion.criterion_id == "DEBT_DATA_ACCURACY" and data_evidence is not None else ("complete connected customer conversation" if status == "pass" else ""),
            "rationale": data_reason if criterion.criterion_id == "DEBT_DATA_ACCURACY" else "test",
        })
    state = next(x for x in criteria if x['criterion_id']=='DEBT_STATE_VERIFIED')
    state['evidence'] = [{'excerpt':"You're still living in New York, correct?",'segment_index':1},
                         {'excerpt':'Yes.','segment_index':2}]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps({"criteria": criteria, "summary": "Debt audit", "branch_answers": {
            "current_enrollment": {"value": "no", "evidence": "I am not enrolled in a debt relief program"},
            "payment_status": {"value": "behind", "evidence": "I am behind on my payments"},
        }})
    ))])


def grade(monkeypatch, transcript, **response_options):
    complete = "complete connected customer conversation. I am not enrolled in a debt relief program. I am behind on my payments. " + transcript
    model_response = response(**response_options)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **_: model_response,
    )))
    monkeypatch.setattr(grading, "get_openai_client", lambda: client)
    monkeypatch.setattr(grading, "detect_call_end", lambda *_: {"call_end_reason": "COMPLETED", "hangup_party": None})
    return grading.grade_program_call(complete, metadata(complete), forced_program="DEBT")


def criterion(result, criterion_id):
    return next(item for item in result["criteria"] if item["criterion_id"] == criterion_id)


@pytest.mark.parametrize("wording", [
    "My debt was $10,000 and after checking it may be $20,000.",
    "I have around $10,000 in credit card debt.",
    "The credit card debt is between $10,000 and $15,000.",
    "My unsecured debt may be closer to $20,000.",
])
def test_accepted_debt_range_and_approximation_pass(monkeypatch, wording):
    result = grade(monkeypatch, wording)
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "pass"
    assert result["overall_status"] == "PASS"
    assert result["review_required"] is False


@pytest.mark.parametrize("wording", [
    "We discussed $15,000 of credit card debt and the qualification questions.",
    "With the program you may finish repayment in roughly three years. Debt is $15,000.",
])
def test_missing_or_paraphrased_timeline_has_no_deduction(monkeypatch, wording):
    result = grade(monkeypatch, wording)
    timeline = criterion(result, "DEBT_SAVINGS_TIMELINE")
    assert timeline["status"] == "not_applicable"
    assert result["overall_status"] == "PASS"
    assert result["review_required"] is False


def test_fluctuation_and_missing_timeline_together_pass(monkeypatch):
    result = grade(monkeypatch, "Credit card debt was around $10,000 but may be closer to $20,000.")
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "pass"
    assert criterion(result, "DEBT_SAVINGS_TIMELINE")["status"] == "not_applicable"
    assert not any(item.get("criterion_id") == "GLOBAL_UNCERTAIN_ANSWER" for item in result["review_flags"])
    assert result["overall_status"] == "PASS"


def test_income_omission_requires_review_despite_accepted_debt_amount(monkeypatch):
    result = grade(
        monkeypatch, "The customer has $15,000 in credit card debt but income was never verified.",
        other_fail="DEBT_INCOME",
    )
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "pass"
    assert criterion(result, "DEBT_INCOME")["status"] == "review_required"
    assert result["score"] is None


def test_unsupported_data_accuracy_failure_requires_review_even_with_amount(monkeypatch):
    result = grade(
        monkeypatch, "The customer has $15,000 in debt and the email was recorded incorrectly.",
        data_status="fail", data_reason="Email information was invented",
    )
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "review_required"
    assert result["score"] is None


def test_acceptable_amount_does_not_overturn_unsupported_adverse_label(monkeypatch):
    result = grade(monkeypatch, "I have $15,000 in credit card debt.", data_status="fail")
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "review_required"
    assert result["score"] is None


def test_verified_data_accuracy_failure_is_not_overridden_by_accepted_amount(monkeypatch):
    quote = "Customer said the agent entered an incorrect email address"
    result = grade(monkeypatch, "I have $15,000 in debt. " + quote,
                   data_status="fail", data_evidence=quote)
    item = criterion(result, "DEBT_DATA_ACCURACY")
    assert item["status"] == "fail"
    assert item["evidence_verified"] is True
    assert result["score"] < 100
