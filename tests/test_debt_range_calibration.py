import json
from types import SimpleNamespace

import pytest

import program_calibration as grading
from calibration_profiles import PROFILES


def metadata(transcript):
    return {
        "database_program": "DEBT", "duration": 300, "audio_usable": True,
        "timestamp_source": "stored_whisper_segments",
        "timestamp_segments": [{"start": 1, "end": 30, "speaker": "Customer", "text": transcript}],
    }


def response(*, data_status="pass", data_reason="Debt amount varied", other_fail=None):
    criteria = []
    for criterion in PROFILES["DEBT"].criteria:
        status = data_status if criterion.criterion_id == "DEBT_DATA_ACCURACY" else (
            "fail" if criterion.criterion_id == other_fail else "pass"
        )
        criteria.append({
            "criterion_id": criterion.criterion_id,
            "status": status,
            "evidence": "complete connected customer conversation",
            "rationale": data_reason if criterion.criterion_id == "DEBT_DATA_ACCURACY" else "test",
        })
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps({"criteria": criteria, "branch_answers": {"current_enrollment": {"value": "no", "evidence": "Customer confirms no current enrollment"}, "comparison_interest": {"value": "yes", "evidence": "Customer wants to compare programs"}, "payment_status": {"value": "behind", "evidence": "Customer is behind on payments"}}, "summary": "Debt audit"})
    ))])


def grade(monkeypatch, transcript, **response_options):
    complete = "complete connected customer conversation. Customer confirms no current enrollment. Customer wants to compare programs. Customer is behind on payments. " + transcript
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


def test_other_debt_qualification_requirements_still_evaluate_normally(monkeypatch):
    result = grade(
        monkeypatch, "The customer has $15,000 in credit card debt but income was never verified.",
        other_fail="DEBT_INCOME",
    )
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "pass"
    assert criterion(result, "DEBT_INCOME")["status"] == "fail"


def test_other_data_accuracy_problem_is_not_hidden_by_in_range_debt(monkeypatch):
    result = grade(
        monkeypatch, "The customer has $15,000 in debt and the email was recorded incorrectly.",
        data_reason="Email information was invented", data_status="fail",
    )
    assert criterion(result, "DEBT_DATA_ACCURACY")["status"] == "fail"
