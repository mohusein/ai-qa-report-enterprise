import copy
import pytest

from calibration_profiles import PROFILES
from program_calibration import score_program_decisions
from transfer_question_policy import resolve, enabled
from test_agent_question_credit import QUESTIONS, turn


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
@pytest.mark.parametrize("reply", [None, "Yes", "No", "I don't want to answer"])
def test_asked_questions_full_credit_independent_of_customer(program, reply):
    segments = [turn(text) for text in QUESTIONS.values()]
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
    for cid in QUESTIONS:
        item = items[cid.replace("DEBT_", program + "_", 1)]
        assert item["status"] == "pass"
        assert item["points_earned"] == item["points"]
        assert item["question_credit_previous_decision"]
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert all(items[cid.replace("DEBT_", program + "_", 1)]["status"] == "review_required"
               for cid in ("DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY", "DEBT_DISQUALIFICATION_ACCURACY"))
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


@pytest.mark.parametrize("cid", ["DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY", "DEBT_DISQUALIFICATION_ACCURACY"])
@pytest.mark.parametrize("status,points", [("pass", 2), ("fail", 0), ("review_required", None)])
def test_transfer_preserves_validated_accuracy_decision(cid, status, points):
    item = dict(criterion_id=cid, status=status, points_earned=points,
                evidence_verified=status != "review_required", rationale="Existing validator decision")
    original = copy.deepcopy(item)
    assert resolve(item, [turn("Hello.")]) == original
    assert item == original
