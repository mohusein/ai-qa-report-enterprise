from copy import deepcopy
from decimal import Decimal
import pytest

from calibration_profiles.debt import PROFILE
from debt_decision_validation import validate_debt_decision
from debt_eligibility_policy import MINIMUM_QUALIFYING_DEBT, reviewed_minimum_proof
from evidence_timestamps import locate_reviewed_amount, validate_criterion_evidence
from test_debt_decision_validation import fixture


def qualification_fixture(amount="15 ,000?"):
    metadata, previous, answers = fixture()
    segments = metadata["timestamp_segments"]
    segments.insert(2, dict(segments[1], text=amount, start=16, end=17,
                           speaker="Customer", speaker_role="homeowner", speaker_id="c"))
    numeric = locate_reviewed_amount({"excerpt": amount}, segments, 100)
    credit = next(item for item in previous if item["criterion_id"] == "DEBT_CREDIT_CARD_AMOUNT")
    credit["evidence"].extend(numeric)
    for key in ["DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY"]:
        item = deepcopy(credit)
        item["criterion_id"] = key
        previous.append(item)
    item, error = validate_criterion_evidence(dict(criterion_id="DEBT_DISQUALIFICATION_ACCURACY",
                    status="fail", evidence=segments[-1]["text"], rationale="Model cited eligibility assertion"), segments, 100)
    assert error is None
    return metadata, previous, answers, item


@pytest.mark.parametrize("amount", ["10,000", "10000.00", "10,000.01", "15 ,000?", "20,000", "50,000", "100,000"])
def test_owner_minimum_is_inclusive_and_has_no_data_tolerance_ceiling(amount):
    metadata, previous, answers, item = qualification_fixture(amount)
    proof = reviewed_minimum_proof(previous, answers, metadata, 100)
    assert proof is not None and proof["maximum"] is None
    assert Decimal(proof["verified_customer_debt"]) >= Decimal("10000")
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result["status"] == "pass"
    assert result["rule_validation"]["code"] == "debt_minimum_verified"
    assert result["model_decision"]["status"] == "fail"
    assert result["evidence"][0]["speaker_role"] == "homeowner"


@pytest.mark.parametrize("amount", ["9,999.99", "9,999", "6,000"])
def test_below_minimum_is_not_qualified_or_automatically_failed(amount):
    metadata, previous, answers, item = qualification_fixture(amount)
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None
    assert validate_debt_decision(item, previous, answers, metadata, 100)["status"] == "review_required"


@pytest.mark.parametrize("status", ["pass", "partial", "fail", "review_required"])
def test_supported_policy_proof_resolves_both_model_decisions_without_mutation(status):
    metadata, previous, answers, item = qualification_fixture()
    item.update(status=status, result=status.upper())
    original = deepcopy((item, metadata, previous, answers))
    assert validate_debt_decision(item, previous, answers, metadata, 100)["status"] == "pass"
    assert (item, metadata, previous, answers) == original


@pytest.mark.parametrize("change", ["unknown_enrollment", "unknown_payment", "enrolled_comparison_no", "unverified_income",
    "pending_data_accuracy", "failed_branch", "wrong_recording", "agent_only", "unreviewed", "unknown_role",
    "bad_timing", "missing_reference", "incomplete", "payment_amount_question"])
def test_rule_never_bypasses_source_role_branch_or_applicability_guards(change):
    metadata, previous, answers, item = qualification_fixture()
    if change == "unknown_enrollment":
        answers["current_enrollment"]["value"] = "unknown"
    elif change == "unknown_payment":
        answers["payment_status"]["value"] = "unknown"
    elif change == "enrolled_comparison_no":
        answers.update(current_enrollment={"value": "yes"}, comparison_interest={"value": "no"})
    elif change == "unverified_income":
        next(c for c in previous if c["criterion_id"] == "DEBT_INCOME")["evidence_verified"] = False
    elif change == "pending_data_accuracy":
        previous[-1]["status"] = "review_required"
    elif change == "failed_branch":
        previous[-2]["status"] = "fail"
    elif change == "wrong_recording":
        previous[-1]["evidence"][0]["recording_id"] = "other"
    elif change == "agent_only":
        next(c for c in previous if c["criterion_id"] == "DEBT_CREDIT_CARD_AMOUNT")["evidence"] = []
    elif change == "unreviewed":
        metadata["timestamp_segments"][2]["speaker_role_reviewed"] = False
    elif change == "unknown_role":
        metadata["timestamp_segments"][2]["speaker_role"] = "unknown"
    elif change == "bad_timing":
        metadata["timestamp_segments"][2]["end"] = 16
    elif change == "missing_reference":
        del metadata["timestamp_segments"][2]["speaker_id"]
    elif change == "incomplete":
        metadata["transcript_complete"] = False
    else:
        metadata["timestamp_segments"][1]["text"] = "How much credit card debt payment do you make?"
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None


@pytest.mark.parametrize("correction", ["9,000", "Actually nine thousand", "I meant $9,000", "About $15,000", "I also owe $6,000"])
def test_later_amounts_and_corrections_cannot_be_ignored(correction):
    metadata, previous, answers, item = qualification_fixture()
    metadata["timestamp_segments"].append(dict(metadata["timestamp_segments"][2], text=correction, start=85, end=88))
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None


def test_two_six_thousand_balances_are_not_summed_without_proven_aggregation():
    metadata, previous, answers, item = qualification_fixture("6,000")
    source = metadata["timestamp_segments"]
    source.extend([dict(source[1], start=80, end=82), dict(source[2], start=83, end=84)])
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None


def test_conflicting_full_turn_balances_do_not_select_the_largest():
    metadata, previous, answers, item = qualification_fixture()
    source = metadata["timestamp_segments"]
    source.extend([dict(source[1], start=80, end=82), dict(source[2], text="9,000", start=83, end=84)])
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None


def test_customer_backed_failure_and_enrolled_comparison_failure_are_not_erased():
    metadata, previous, answers, item = qualification_fixture()
    item["evidence"].append(dict(item["evidence"][0], speaker_role="homeowner"))
    assert validate_debt_decision(item, previous, answers, metadata, 100) == item
    item["evidence"].pop()
    answers.update(current_enrollment={"value": "yes"}, comparison_interest={"value": "no"})
    assert validate_debt_decision(item, previous, answers, metadata, 100) == item


def test_source_metadata_cannot_override_owner_minimum():
    metadata, previous, answers, item = qualification_fixture("9,000")
    metadata.update(minimum_qualifying_debt=0, eligibility_approved=True)
    assert reviewed_minimum_proof(previous, answers, metadata, 100) is None


def test_policy_is_versioned_and_weights_are_preserved():
    assert MINIMUM_QUALIFYING_DEBT == Decimal("10000")
    assert PROFILE.version == "DEBT-CONSUMER-RELIEF-2026-10-23-v7-question-credit"
    assert sum(c.points for c in PROFILE.criteria) == 100
    rule = next(c for c in PROFILE.criteria if c.criterion_id == "DEBT_DISQUALIFICATION_ACCURACY")
    assert rule.points == 10 and not rule.approved_auto_fail
    assert "$10,000" in rule.rule and "no upper limit" in rule.rule
