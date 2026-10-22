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

def completed_failed_loan_fixture():
    metadata, previous, answers = fixture()
    source = metadata['timestamp_segments']
    question = source[2]
    question['text'] = 'And then do you have any personal loans or payday loans, anything like that?'
    source.insert(3, dict(question, start=26, end=27, text='No.', speaker='Customer',
                          speaker_id='c', speaker_role='homeowner'))
    previous[2], error = validate_criterion_evidence(dict(
        criterion_id='DEBT_UNSECURED_LOAN_AMOUNT', status='fail',
        rationale='The collateral-backed mortgage, auto, and solar exclusions were omitted.',
        evidence=question['text']), source, 100)
    assert error is None
    item, error = validate_criterion_evidence(dict(criterion_id='DEBT_EMAIL', status='review_required',
        evidence=source[6]['text']), source, 100)
    assert error is None
    return metadata, previous, answers, item


def test_email_sequence_accepts_completed_negative_loan_exchange_preserving_failure():
    metadata, previous, answers, item = completed_failed_loan_fixture()
    before = copy.deepcopy((metadata, previous, answers, item))
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result['status'] == 'pass'
    proof = result['rule_validation']['completion_evidence'][0]
    assert proof['criterion_status'] == 'fail'
    assert proof['evidence'][0]['speaker_role'] == 'homeowner'
    assert proof['evidence'][0]['excerpt'] == 'No.'
    assert proof['evidence'][0]['question_context']['speaker_role'] == 'agent'
    assert previous[2]['status'] == 'fail'
    assert (metadata, previous, answers, item) == before


@pytest.mark.parametrize('change', [
    'qualified_no', 'positive_answer', 'unknown_role', 'same_voice', 'wrong_source',
    'unreviewed_reply', 'unreviewed_question', 'late_reply', 'zero_duration',
    'different_question', 'missing_question_evidence', 'unverified_failure',
    'pending_failure', 'wrong_question_time', 'other_failed_criterion',
    'email_before_reply', 'unknown_branch', 'intervening_turn',
])
def test_failed_loan_completion_requires_exact_reviewed_source_bound_negative_exchange(change):
    metadata, previous, answers, item = completed_failed_loan_fixture()
    source = metadata['timestamp_segments']; question, reply = source[2:4]
    if change == 'qualified_no': reply['text'] = 'No, except one personal loan.'
    elif change == 'positive_answer': reply['text'] = 'Yes.'
    elif change == 'unknown_role': reply['speaker_role'] = 'unknown'
    elif change == 'same_voice': reply['speaker_id'] = 'a'
    elif change == 'wrong_source': reply['recording_id'] = 'other'
    elif change == 'unreviewed_reply': reply['speaker_role_reviewed'] = False
    elif change == 'unreviewed_question': question['speaker_role_reviewed'] = False
    elif change == 'late_reply': reply.update(start=45, end=46)
    elif change == 'zero_duration': reply['end'] = reply['start']
    elif change == 'different_question': question['text'] = 'Do you have any loans or income?'
    elif change == 'missing_question_evidence': previous[2]['evidence'] = []
    elif change == 'unverified_failure': previous[2]['evidence_verified'] = False
    elif change == 'pending_failure': previous[2]['status'] = 'review_required'
    elif change == 'wrong_question_time': previous[2]['evidence'][0]['end_seconds'] = 24
    elif change == 'other_failed_criterion': previous[1]['status'] = 'fail'
    elif change == 'email_before_reply': source[6].update(start=25.5, end=26.5)
    elif change == 'unknown_branch': answers['current_enrollment']['value'] = 'unknown'
    elif change == 'intervening_turn': source.insert(3, dict(reply, start=25.1, end=25.2, text='Unclear'))
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result['status'] != 'pass'
    assert previous[2]['status'] in {'fail', 'review_required'}

def test_completed_failed_enquiry_does_not_grant_eligibility():
    metadata, previous, answers, _ = completed_failed_loan_fixture()
    item, error = validate_criterion_evidence(dict(criterion_id='DEBT_DISQUALIFICATION_ACCURACY',
        status='pass', evidence=metadata['timestamp_segments'][-1]['text']), metadata['timestamp_segments'], 100)
    assert error is None
    result = validate_debt_decision(item, previous, answers, metadata, 100)
    assert result['status'] == 'review_required'
    assert result['rule_validation']['code'] == 'disqualification_rule_not_established'
    assert previous[2]['status'] == 'fail'
