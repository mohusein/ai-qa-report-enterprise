import copy
import pytest

from debt_decision_validation import validate_debt_decision
from evidence_timestamps import validate_criterion_evidence
from program_calibration import _prompt
from calibration_profiles import PROFILES


BRANCH_IDS = ["DEBT_CURRENT_ENROLLMENT", "DEBT_CREDIT_CARD_AMOUNT",
              "DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_PAYMENT_STATUS", "DEBT_INCOME"]


def fixture():
    common = dict(ingestion_id=7, recording_id="r", speaker_role_reviewed=True,
                  speaker="Agent", speaker_role="agent", speaker_id="a")
    texts = ["Are you enrolled in a debt relief program?", "How much credit card debt do you have?",
             "How much unsecured personal loan debt do you have?", "Are you making minimum payments?",
             "Do you have an income right now?"]
    segments = [dict(common, text=text, start=index * 10, end=index * 10 + 5)
                for index, text in enumerate(texts)]
    segments += [dict(common, text="Would you like to provide an email address at this time?", start=60, end=65),
                 dict(common, text="I would rather not provide an email address.", start=66, end=69,
                      speaker="Customer", speaker_role="homeowner", speaker_id="c"),
                 dict(common, text="Based on that you are eligible for the debt relief program.", start=70, end=75)]
    metadata = dict(timestamp_segments=segments, transcript_complete=True, transcript_status="completed")
    previous = []
    for index, criterion_id in enumerate(BRANCH_IDS):
        item, error = validate_criterion_evidence(dict(criterion_id=criterion_id, status="pass",
                    evidence=segments[index]["text"]), segments, 100)
        assert error is None
        previous.append(item)
    answers = {"current_enrollment": {"value": "no"}, "payment_status": {"value": "current"}}
    return metadata, previous, answers


def model_item(metadata, criterion_id, status):
    index = 5 if criterion_id == "DEBT_EMAIL" else 7
    item, error = validate_criterion_evidence(dict(criterion_id=criterion_id, status=status,
        rationale="model explanation", evidence=metadata["timestamp_segments"][index]["text"]),
        metadata["timestamp_segments"], 100)
    assert error is None
    return item


@pytest.mark.parametrize("status", ["pass", "partial", "fail", "review_required"])
def test_email_request_not_collection_is_consistent_and_auditable(status):
    metadata, previous, answers = fixture()
    item = model_item(metadata, "DEBT_EMAIL", status)
    original = copy.deepcopy((item, metadata, previous, answers))
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result["status"] == "pass" and result["result"] == "PASS"
    assert result["model_decision"]["status"] == status
    assert result["rule_validation"]["code"] == "email_request_after_branch"
    assert result["evidence"][0]["start_seconds"] == 60
    assert (item, metadata, previous, answers) == original


@pytest.mark.parametrize("change", ["pending_branch", "failed_branch", "early_request", "wrong_source", "missing_branch", "unknown_enrollment", "unknown_payment", "behind_without_months"])
def test_email_requires_supported_complete_ordered_branch(change):
    metadata, previous, answers = fixture()
    item = model_item(metadata, "DEBT_EMAIL", "pass")
    if change == "pending_branch":
        previous[2]["status"] = "review_required"
    elif change == "failed_branch":
        previous[2]["status"] = "fail"
    elif change == "early_request":
        previous[-1]["evidence"][0]["end_seconds"] = 67
    elif change == "wrong_source":
        previous[-1]["evidence"][0]["recording_id"] = "other"
    elif change == "missing_branch":
        previous.pop()
    elif change == "unknown_enrollment":
        answers["current_enrollment"]["value"] = "unknown"
    elif change == "unknown_payment":
        answers["payment_status"]["value"] = "unknown"
    else:
        answers["payment_status"]["value"] = "behind"
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result["status"] == "review_required"


@pytest.mark.parametrize("change", ["unreviewed", "unknown_role", "non_request", "invalid_evidence", "incomplete", "multiple_requests"])
def test_email_does_not_bypass_evidence_or_role_guards(change):
    metadata, previous, answers = fixture()
    item = model_item(metadata, "DEBT_EMAIL", "review_required")
    if change == "unreviewed":
        metadata["timestamp_segments"][0]["speaker_role_reviewed"] = False
    elif change == "unknown_role":
        metadata["timestamp_segments"][5]["speaker_role"] = "unknown"
    elif change == "non_request":
        metadata["timestamp_segments"][5]["text"] = "I am not going to ask for your email address."
    elif change == "invalid_evidence":
        item["evidence_verified"] = False
    elif change == "incomplete":
        metadata["transcript_complete"] = False
    else:
        metadata["timestamp_segments"].append(dict(metadata["timestamp_segments"][5], start=80, end=85))
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result["status"] == "review_required"


@pytest.mark.parametrize("status", ["pass", "partial", "fail", "review_required"])
def test_eligibility_claim_alone_cannot_prove_disqualification_compliance(status):
    metadata, previous, answers = fixture()
    item = model_item(metadata, "DEBT_DISQUALIFICATION_ACCURACY", status)
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result["status"] == "review_required"
    assert result["rule_validation"]["code"] == "disqualification_rule_not_established"
    assert result["model_decision"]["status"] == status
    assert result["evidence"] == item["evidence"]


def test_explicit_enrolled_comparison_refusal_failure_is_preserved():
    metadata, previous, answers = fixture()
    answers.update(current_enrollment={"value": "yes"}, comparison_interest={"value": "no"})
    item = model_item(metadata, "DEBT_DISQUALIFICATION_ACCURACY", "fail")
    assert validate_debt_decision(item, previous, answers, metadata, 100) == item


def test_customer_disqualification_evidence_is_not_replaced_by_claim_only_guard():
    metadata, previous, answers = fixture()
    item = model_item(metadata, "DEBT_DISQUALIFICATION_ACCURACY", "fail")
    item["evidence"].append(dict(item["evidence"][0], speaker_role="homeowner"))
    assert validate_debt_decision(item, previous, answers, metadata, 100) == item


def test_debt_prompt_describes_request_and_disqualification_boundaries_only_for_debt():
    metadata, _, _ = fixture()
    transcript = " ".join(turn["text"] for turn in metadata["timestamp_segments"])
    prompt = _prompt(PROFILES["DEBT"], transcript, metadata, "COMPLETE_CALL")
    assert "customer refusal alone does not justify partial or fail" in prompt
    assert "Do not invent eligibility thresholds" in prompt
    assert "DEBT decision boundaries" not in _prompt(PROFILES["VA"], transcript, metadata, "COMPLETE_CALL")
