import copy
import pytest

from calibration_profiles import PROFILES
from program_calibration import score_program_decisions
from transfer_question_policy import resolve, enabled, OUTCOMES, CONDITIONAL
from test_agent_question_credit import QUESTIONS, turn


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
@pytest.mark.parametrize("reply", [None, "Yes", "No", "I don't want to answer"])
@pytest.mark.parametrize("path", ["all", "enrolled", "unenrolled"])
def test_asked_questions_full_credit_independent_of_customer(program, reply, path):
    asked = {cid: text for cid, text in QUESTIONS.items()
             if path == "all" or cid not in CONDITIONAL or CONDITIONAL[cid] == path}
    segments = [turn(text) for text in asked.values()]
    segments += [turn("Do you still live in Texas?"), turn("What is your email address?")]
    if reply:
        segments.append({**turn(reply), "speaker_role": "customer", "speaker_id": "customer"})
    raw = {"criteria": [dict(criterion_id=c.criterion_id, status="review_required",
                             evidence=[], rationale="No customer answer")
                         for c in PROFILES[program].criteria]}
    # Agent conduct items remain governed by the normal rubric.
    disclosures = ["Hello Pat, I am Alex calling from " + (
        "Consumer Relief" if program == "DEBT" else "Sterling Financial Group") + ".",
        "This call is on a recorded line.", "This debt relief program is for Texas residents."]
    for item, text in zip(raw["criteria"][:3], disclosures):
        item.update(status="pass", evidence=[{"segment_index": len(segments), "excerpt": text}],
                    rationale="Agent provided the required statement.")
        segments.append(turn(text))
    original = copy.deepcopy(raw)
    result = score_program_decisions("Synthetic complete transfer", {
        "transfer_status": "XFER", "transcript_complete": True,
        "timestamp_segments": segments}, raw, program=program)
    items = {c["criterion_id"]: c for c in result["criteria"]}
    for cid in asked:
        item = items[cid.replace("DEBT_", program + "_", 1)]
        assert item["status"] == "pass"
        assert item["points_earned"] == item["points"]
        assert item["question_credit_previous_decision"]
    assert not result["review_flags"]
    assert result["overall_status"] == "PASS"
    assert result["score"] == 100
    for cid in OUTCOMES:
        item = items[cid.replace("DEBT_", program + "_", 1)]
        assert item["status"] == "pass"
        assert item["points_earned"] == item["points"]
        assert item["evidence_verified"]
        assert "branch_blockers" not in item
    assert raw == original


def test_inactive_conditional_path_is_not_applicable():
    item = dict(criterion_id="DEBT_ENROLLED_PROVIDER", status="review_required")
    assert resolve(item, [turn(QUESTIONS["DEBT_INCOME"])])["status"] == "not_applicable"
    assert item["status"] == "review_required"


def test_missing_question_on_active_agent_path_does_not_get_credit():
    item = dict(criterion_id="DEBT_ENROLLED_PROVIDER", status="review_required")
    assert resolve(item, [turn(QUESTIONS["DEBT_COMPARE_INTEREST"])])["status"] == "fail"


def test_policy_only_applies_to_debt_transfers():
    assert enabled("IDRDEBT", {"transfer_status": "XFER"})
    assert not enabled("DEBT", {})
    assert not enabled("MAGNOLIA", {"is_transfer": True})


@pytest.mark.parametrize("cid,text", [
    ("DEBT_INCOME", "Okay, and you do have an income, correct?"),
    ("DEBT_INCOME", "So it's safe to assume you have some sort of income then?"),
    ("DEBT_EMAIL", "Would you also like to provide an email?"),
    ("DEBT_EMAIL", "It shows you don't have an email on our file. Would you like to put one there?"),
    ("DEBT_STATE_VERIFIED", "Are you still in Texas, sir?"),
])
def test_stored_transfer_question_variants(cid, text):
    item = resolve(dict(criterion_id=cid, status="review_required"), [turn(text)])
    assert item["status"] == "pass"


def test_state_statement_does_not_count_as_a_question():
    from debt_question_credit import find_agent_question
    assert find_agent_question("DEBT_STATE_VERIFIED", [turn("You're living in Texas.")]) is None
    assert find_agent_question("DEBT_STATE_VERIFIED", [turn("You're living in Texas, correct?")])


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
@pytest.mark.parametrize("outcome", sorted(OUTCOMES))
@pytest.mark.parametrize("path", ["enrolled", "unenrolled"])
def test_outcome_credit_uses_applicable_agent_questions(program, outcome, path):
    segments = [turn(text) for cid, text in QUESTIONS.items()
                if cid not in CONDITIONAL or CONDITIONAL[cid] == path]
    segments += [turn("Do you still live in Texas?"), turn("What is your email address?")]
    previous = dict(criterion_id=outcome.replace("DEBT_", program + "_", 1),
                    status="not_applicable", points_earned=None,
                    branch_blockers={"current_enrollment": "unknown"},
                    evidence_validation_reason="Customer answer missing")
    original = copy.deepcopy(previous)
    result = resolve(previous, segments)
    assert result["status"] == "pass"
    assert result["result"] == "PASS"
    assert result["evidence_verified"]
    assert all(e["speaker_role"] == "agent" for e in result["evidence"])
    assert "branch_blockers" not in result
    assert "evidence_validation_reason" not in result
    assert result["question_credit_previous_decision"] == original
    assert previous == original


@pytest.mark.parametrize("outcome", sorted(OUTCOMES))
@pytest.mark.parametrize("omitted", ["DEBT_INCOME", "DEBT_CURRENT_ENROLLMENT"])
def test_outcome_missing_question_fails_instead_of_exclusion_or_pending(outcome, omitted):
    # The provider enquiry also establishes whether the agent is working with
    # a debt-relief company, so omit that entire path for this negative case.
    segments = [turn(text) for cid, text in QUESTIONS.items() if cid != omitted
                and not (omitted == "DEBT_CURRENT_ENROLLMENT"
                         and CONDITIONAL.get(cid) == "enrolled")]
    segments += [turn("Do you still live in Texas?"), turn("What is your email address?")]
    result = resolve(dict(criterion_id=outcome, status="pass", points_earned=15), segments)
    assert result["status"] == "fail"
    assert result["result"] == "FAIL"
    assert not result["evidence_verified"]
    assert omitted in result["rationale"]


@pytest.mark.parametrize("role", ["customer", "specialist", "unknown"])
def test_unverified_or_nonagent_questions_do_not_receive_outcome_credit(role):
    segments = [{**turn(text), "speaker_role": role} for text in QUESTIONS.values()]
    for cid in OUTCOMES | {"DEBT_CURRENT_ENROLLMENT", "DEBT_STATE_VERIFIED", "DEBT_EMAIL"}:
        result = resolve(dict(criterion_id=cid, status="review_required"), segments)
        assert result["status"] == "fail"


@pytest.mark.parametrize("outcome", sorted(OUTCOMES))
def test_transfer_alone_does_not_award_outcome_credit(outcome):
    assert resolve(dict(criterion_id=outcome, status="not_applicable"), [])["status"] == "fail"
