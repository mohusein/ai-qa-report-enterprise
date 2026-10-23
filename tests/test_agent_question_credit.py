import copy
import json

import pytest

from calibration_profiles import PROFILES
from debt_question_credit import find_agent_question, apply_agent_question_credit
import program_calibration as calibration
from test_program_calibrations import response_for, metadata, install_response, COMPLETE_TRANSCRIPT


QUESTIONS = {
    "DEBT_CURRENT_ENROLLMENT": "Are you currently taking advantage of a debt relief program?",
    "DEBT_ENROLLED_PROVIDER": "Which debt relief company are you working with?",
    "DEBT_COMPARE_INTEREST": "Would you like to compare providers and savings?",
    "DEBT_ENROLLED_UNSETTLED_AMOUNT": "How much enrolled debt remains unsettled?",
    "DEBT_CREDIT_CARD_AMOUNT": "How much credit card debt do you have?",
    "DEBT_UNSECURED_LOAN_AMOUNT": "Do you have any unsecured personal loans?",
    "DEBT_PAYMENT_STATUS": "Are you making minimum payments or are you behind?",
    "DEBT_MONTHS_BEHIND": "How many months behind are you?",
    "DEBT_INCOME": "Do you currently have an income right now?",
}


def turn(text, **changes):
    return dict(text=text, speaker_role="agent", speaker_id="original-agent",
                ingestion_id=1, recording_id="synthetic", **changes)


@pytest.mark.parametrize("criterion_id,text", QUESTIONS.items())
def test_agent_question_needs_no_customer_reply_or_audio_timestamp(criterion_id, text):
    proof = find_agent_question(criterion_id, [turn(text)])
    assert proof["status"] == "pass"
    assert proof["evidence_verified"] is True
    assert proof["evidence"][0]["speaker_role"] == "agent"
    assert proof["timestamp_verified"] is False


@pytest.mark.parametrize("changes", [
    {"speaker_role": "unknown"}, {"speaker_role": "customer"},
    {"speaker_role": "specialist"}, {"speaker_id": None},
    {"recording_id": None, "ingestion_id": None},
    {"grading_authorized": False}, {"speaker_role_reviewed": False},
])
def test_question_credit_requires_stored_agent_source(changes):
    source = turn(QUESTIONS["DEBT_INCOME"])
    source.update(changes)
    assert find_agent_question("DEBT_INCOME", [source]) is None


def test_contextual_role_hypothesis_cannot_supply_agent_identity():
    source = turn(QUESTIONS["DEBT_INCOME"])
    source.update(speaker_role="unknown", contextual_role={"role": "agent", "grading_authorized": True})
    assert find_agent_question("DEBT_INCOME", [source]) is None


@pytest.mark.parametrize("text", [
    "You have an income.", "You should ask: do you have an income?",
    "I asked do you have an income?",
    "I didn't ask whether you have an income.",
    "If I ask do you have an income, would that be okay?",
])
def test_statements_and_hypothetical_questions_do_not_receive_credit(text):
    assert find_agent_question("DEBT_INCOME", [turn(text)]) is None


def test_screenshot_amount_question_requires_its_credit_card_context():
    sources = [turn("Do you have any credit card debt sir?"),
               {**turn("I got a few credit cards."), "speaker_role": "unknown"},
               turn("Okay, well how much do you owe on those?")]
    assert find_agent_question("DEBT_CREDIT_CARD_AMOUNT", sources)["status"] == "pass"
    assert find_agent_question("DEBT_CREDIT_CARD_AMOUNT", sources[-1:]) is None
    sources[0]["recording_id"] = "different-source"
    assert find_agent_question("DEBT_CREDIT_CARD_AMOUNT", sources) is None


def test_screenshot_garbled_payment_and_income_questions_are_enquiries():
    assert find_agent_question("DEBT_PAYMENT_STATUS", [
        turn("and are you making your rental impumas or are you behind"),
    ])["status"] == "pass"
    assert find_agent_question("DEBT_INCOME", [
        turn("okay and so it's safe to say that you have an income right now?"),
    ])["status"] == "pass"


@pytest.mark.parametrize("criterion_id,text", [
    ("DEBT_CREDIT_CARD_AMOUNT", "What is the balance on your credit cards?"),
    ("DEBT_INCOME", "What is your monthly income?"),
    ("DEBT_INCOME", "How much income do you receive?"),
    ("DEBT_UNSECURED_LOAN_AMOUNT", "Any personal loans?"),
])
def test_equivalent_question_wording_earns_credit(criterion_id, text):
    assert find_agent_question(criterion_id, [turn(text)])["status"] == "pass"


def test_resolved_question_archives_pending_branch_message():
    previous = dict(criterion_id="DEBT_INCOME", status="review_required",
                    branch_blockers={"current_enrollment": {"value": "unknown"}},
                    rationale="The required branch answer could not be verified.",
                    evidence_validation_code="excerpt_mismatch")
    original = copy.deepcopy(previous)
    proof = find_agent_question("DEBT_INCOME", [turn(QUESTIONS["DEBT_INCOME"])])
    result = apply_agent_question_credit(previous, proof)
    assert "branch_blockers" not in result
    assert "evidence_validation_code" not in result
    assert result["question_credit_previous_decision"] == original
    assert previous == original


def grade_questions(monkeypatch, *, known_branch=False, omit=()):
    response = response_for(PROFILES["DEBT"])
    payload = json.loads(response.choices[0].message.content)
    if not known_branch:
        payload["branch_answers"] = {}
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    md = metadata("DEBT")
    md["timestamp_segments"] += [
        dict(turn(text), start=100+i*5, end=104+i*5)
        for i, (key, text) in enumerate(QUESTIONS.items()) if key not in omit
    ]
    return calibration.grade_program_call(COMPLETE_TRANSCRIPT, md)


def test_full_pipeline_credits_all_asked_questions_without_inventing_branch_answers(monkeypatch):
    result = grade_questions(monkeypatch)
    items = {item["criterion_id"]: item for item in result["criteria"]}
    for key in QUESTIONS:
        assert items[key]["status"] == "pass"
        assert items[key]["points_earned"] == items[key]["points"]
        assert not items[key].get("branch_blockers")
    assert all(answer["value"] == "unknown" for answer in result["branch_answers"].values())


def test_verified_exclusions_remain_not_applicable_even_if_extra_questions_were_asked(monkeypatch):
    result = grade_questions(monkeypatch, known_branch=True)
    items = {item["criterion_id"]: item for item in result["criteria"]}
    assert items["DEBT_ENROLLED_PROVIDER"]["status"] == "not_applicable"
    assert items["DEBT_COMPARE_INTEREST"]["status"] == "not_applicable"


def test_unasked_conditional_questions_still_need_applicability(monkeypatch):
    result = grade_questions(monkeypatch, omit={"DEBT_ENROLLED_PROVIDER"})
    item = next(item for item in result["criteria"] if item["criterion_id"] == "DEBT_ENROLLED_PROVIDER")
    assert item["status"] == "review_required"
    assert item["points_earned"] is None
    assert result["overall_status"] == "REVIEW_REQUIRED"


def test_question_credit_cannot_establish_data_accuracy_or_eligibility():
    for key in ("DEBT_DATA_ACCURACY", "DEBT_DISQUALIFICATION_ACCURACY", "DEBT_BRANCH_ACCURACY"):
        assert find_agent_question(key, [turn(text) for text in QUESTIONS.values()]) is None


def test_question_only_points_do_not_verify_facts_or_force_an_overall_pass():
    md = dict(transcript_status="completed", transcript_complete=True,
              timestamp_segments=[turn(text) for text in QUESTIONS.values()])
    raw = {"criteria": [dict(criterion_id=criterion.criterion_id,
            status="review_required", evidence=[], rationale="No verified customer answer.")
            for criterion in PROFILES["DEBT"].criteria], "branch_answers": {}}
    result = calibration.score_program_decisions(
        "Synthetic complete call", md, raw, program="DEBT", call_type="COMPLETE_CALL",
    )
    items = {item["criterion_id"]: item for item in result["criteria"]}
    assert all(items[key]["status"] == "pass" for key in QUESTIONS)
    assert items["DEBT_DISQUALIFICATION_ACCURACY"]["status"] == "review_required"
    assert items["DEBT_DATA_ACCURACY"]["status"] == "review_required"
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["score"] is None


def test_screenshot_qualified_unknown_reply_does_not_block_question_credit():
    question = turn(QUESTIONS["DEBT_CURRENT_ENROLLMENT"])
    reply = {**turn("No, it's just refinancing where you put money in an escrow account."),
             "speaker_role": "unknown", "speaker_id": "unresolved-customer"}
    raw = {"current_enrollment": {"value": "no", "evidence": [
        {"segment_index": index, "excerpt": source["text"]}
        for index, source in enumerate([question, reply])
    ]}}
    answer = calibration.validate_debt_branch_answers(raw, [question, reply], None)["current_enrollment"]
    assert answer["value"] == "unknown"
    assert find_agent_question("DEBT_CURRENT_ENROLLMENT", [question, reply])["status"] == "pass"


@pytest.mark.parametrize("criterion_id,text", [
    ("DEBT_INCOME", "Do you have any questions? Our program helps people who have income."),
    ("DEBT_CREDIT_CARD_AMOUNT", "How much time do you have? This program helps with credit card debt."),
    ("DEBT_CURRENT_ENROLLMENT", "Are you using a phone while I explain our debt relief program?"),
    ("DEBT_PAYMENT_STATUS", "Do you have questions about payments? Our clients are behind."),
    ("DEBT_COMPARE_INTEREST", "Would you like a callback? We compare providers and savings."),
    ("DEBT_INCOME", "It's safe to say that you have an income."),
    ("DEBT_INCOME", "You have an income right now."),
    ("DEBT_INCOME", "Do you have income tax debt?"),
    ("DEBT_INCOME", "What is your income tax debt?"),
    ("DEBT_INCOME", "Do you have income protection insurance?"),
    ("DEBT_INCOME", "Are you currently receiving income tax refunds?"),
    ("DEBT_INCOME", "How much income do you receive statements for?"),
    ("DEBT_CREDIT_CARD_AMOUNT", "How much credit card debt can this program erase?"),
    ("DEBT_ENROLLED_PROVIDER", "Which company are you working with?"),
    ("DEBT_PAYMENT_STATUS", "You are behind."),
    ("DEBT_PAYMENT_STATUS", "You're making minimum payments."),
    ("DEBT_PAYMENT_STATUS", "Are you behind schedule?"),
    ("DEBT_UNSECURED_LOAN_AMOUNT", "Our program can help with any personal loans."),
    ("DEBT_UNSECURED_LOAN_AMOUNT", "I can help you settle any unsecured loans."),
])
def test_unrelated_question_does_not_credit_a_topic_statement(criterion_id, text):
    assert find_agent_question(criterion_id, [turn(text)]) is None


@pytest.mark.parametrize("reply", [
    "No, I only have personal loans.", "I have credit cards and personal loans.",
    "No credit cards; only medical bills.",
])
def test_card_amount_pronoun_does_not_cross_a_changed_subject(reply):
    sources = [turn("Do you have any credit card debt?"),
               {**turn(reply), "speaker_role": "customer", "speaker_id": "customer"},
               turn("How much do you owe on those?")]
    assert find_agent_question("DEBT_CREDIT_CARD_AMOUNT", sources) is None
