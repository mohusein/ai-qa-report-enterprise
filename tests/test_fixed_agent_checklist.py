import copy

import pytest

from calibration_profiles import PROFILES
from program_calibration import score_program_decisions, _prompt
from transfer_question_policy import QUESTIONS, POLICY, profile_for, resolve
from test_agent_question_credit import QUESTIONS as QUESTION_TEXT, turn


TEXT = {**QUESTION_TEXT, "DEBT_STATE_VERIFIED": "Do you still live in Texas?",
        "DEBT_EMAIL": "What is your email address?"}


def fixture(program="DEBT", asked=None, *, reply=None, complete=True):
    if asked is None:
        asked = set(QUESTIONS)
    segments = [turn(TEXT[key]) for key in sorted(asked)]
    disclosures = ["Hello Pat, I am Alex calling from " + (
        "Consumer Relief Group" if program == "DEBT" else "Sterling Financial Group") + ".",
        "This call is on a recorded line.", "This debt relief program is for Texas residents."]
    start = len(segments)
    segments += [turn(text) for text in disclosures]
    if reply is not None:
        segments.append({**turn(reply), "speaker_role": "unknown", "speaker_id": "customer"})
    raw = {"criteria": [dict(criterion_id=c.criterion_id, status="not_applicable",
                             evidence=[], rationale="Model followed a customer branch.")
                         for c in PROFILES[program].criteria]}
    for item, index in zip(raw["criteria"][:3], range(start, start + 3)):
        item.update(status="pass", evidence=[{"segment_index": index, "excerpt": segments[index]["text"]}])
    md = dict(transfer_status="XFER", transcript_complete=complete,
              timestamp_segments=segments)
    return md, raw


def grade(program="DEBT", asked=None, **kwargs):
    md, raw = fixture(program, asked, **kwargs)
    return score_program_decisions("Synthetic complete transfer", md, raw, program=program)


@pytest.mark.parametrize("program,total", [("DEBT", 65), ("IDRDEBT", 14)])
@pytest.mark.parametrize("reply", [None, "Yes", "No", "I refuse to answer", "Maybe, I don't know"])
def test_answers_are_optional_and_do_not_change_score_or_checklist(program, total, reply):
    result = grade(program, reply=reply)
    assert result["score"] == 100
    assert result["overall_status"] == "PASS"
    assert result["agent_performance"]["possible_points"] == total
    assert result["customer_qualification"]["status"] == "UNVERIFIED"
    assert result["customer_qualification"]["assessed"] is False
    assert result["grading_version"] == POLICY
    assert "Customer qualification: UNVERIFIED" in result["summary"]


@pytest.mark.parametrize("program,total", [("DEBT", 65), ("IDRDEBT", 14)])
def test_omitted_questions_are_zero_and_cannot_shrink_denominator(program, total):
    result = grade(program, asked={"DEBT_CURRENT_ENROLLMENT"}, reply="No, I am not enrolled")
    assert result["agent_performance"]["possible_points"] == total
    by_id = {item["criterion_id"]: item for item in result["criteria"]}
    for key in QUESTIONS - {"DEBT_CURRENT_ENROLLMENT"}:
        item = by_id[key.replace("DEBT_", program + "_", 1)]
        assert item["status"] == "fail"
        assert item["points_earned"] == 0
        assert item["points"] > 0
    assert not result["review_required"]


@pytest.mark.parametrize("question_count,expected_score,result", [(3, 6/14*100, "FAIL"),
    (4, 50, "FAIL"), (5, 8/14*100, "PASS")])
def test_threshold_is_strictly_greater_than_50(question_count, expected_score, result):
    graded = grade("IDRDEBT", asked=set(sorted(QUESTIONS)[:question_count]))
    assert graded["score"] == pytest.approx(expected_score)
    assert graded["overall_status"] == result


def test_answer_dependent_outcomes_are_not_passed_or_scored():
    result = grade()
    for item in result["criteria"]:
        if item["criterion_id"].endswith(("BRANCH_ACCURACY", "DATA_ACCURACY", "DISQUALIFICATION_ACCURACY")):
            assert item["status"] == "not_applicable"
            assert item["points"] == 0
            assert item["question_credit_previous_decision"]


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
def test_effective_rubric_has_no_conditional_questions_and_versions_policy(program):
    profile = profile_for(PROFILES[program], {"transfer_status": "XFER"})
    assert profile.version == program + "-" + POLICY
    questions = [c for c in profile.criteria if c.criterion_id.replace("IDRDEBT_", "DEBT_", 1) in QUESTIONS]
    assert len(questions) == 11
    assert all(c.conditional is None for c in questions)
    prompt = _prompt(PROFILES[program], "Synthetic source", {"transfer_status": "XFER",
        "timestamp_segments": [turn(TEXT["DEBT_INCOME"])]}, "COMPLETE_CALL")
    assert "Every question is required on the fixed checklist" in prompt
    assert "Required only when" not in prompt


def test_source_uncertainty_is_not_converted_to_a_missing_question():
    item = {"criterion_id": "DEBT_ENROLLED_PROVIDER", "status": "review_required"}
    source = [turn(TEXT["DEBT_INCOME"]), {**turn("Which debt relief company are you working with?"),
                                         "speaker_role": "unknown"}]
    assert resolve(item, source, metadata={"transcript_complete": True})["status"] == "review_required"
    assert resolve(item, [turn(TEXT["DEBT_INCOME"])], metadata={})["status"] == "review_required"


def test_ingested_complete_valid_audio_can_establish_question_absence():
    item = {"criterion_id": "DEBT_ENROLLED_PROVIDER", "status": "review_required"}
    source = [turn(TEXT["DEBT_INCOME"])]
    assert resolve(item, source, metadata={"transcript_status": "completed",
        "audio_validation_status": "valid"})["status"] == "fail"
    assert resolve(item, source, metadata={"transcript_status": "completed",
        "audio_validation_status": "valid", "recording_incomplete": True})["status"] == "review_required"


def test_incomplete_calls_cannot_be_scored_and_input_history_is_preserved():
    md, raw = fixture(complete=False)
    with pytest.raises(ValueError, match="complete"):
        score_program_decisions("Incomplete call", md, raw, program="DEBT")
    md, raw = fixture()
    original = copy.deepcopy((md, raw))
    score_program_decisions("Synthetic transfer", md, raw, program="DEBT")
    assert (md, raw) == original


def test_customer_cannot_supply_the_agent_disclosure():
    md, raw = fixture()
    for source in md["timestamp_segments"]:
        if source["text"] == "This call is on a recorded line.":
            source.update(speaker_role="customer", speaker_id="customer")
    result = score_program_decisions("Synthetic transfer", md, raw, program="DEBT")
    item = next(item for item in result["criteria"] if item["criterion_id"] == "DEBT_RECORDED_LINE")
    assert item["status"] == "review_required"
    assert result["agent_performance"]["possible_points"] == 65


def test_non_transfer_rubric_is_unchanged():
    assert profile_for(PROFILES["DEBT"], {}) is PROFILES["DEBT"]
    assert profile_for(PROFILES["VA"], {"transfer_status": "XFER"}) is PROFILES["VA"]


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
@pytest.mark.parametrize("question", ["Are you in debt?", "Are you in a debt relief program?", "Are you still in the program?"])
def test_enrollment_is_not_a_state_question(program, question):
    from debt_question_credit import find_agent_question
    cid = program + "_STATE_VERIFIED"
    assert find_agent_question(cid, [turn(question)]) is None
    assert resolve({"criterion_id": cid}, [turn(question)], metadata={"transcript_complete": True})["status"] == "fail"


@pytest.mark.parametrize("cid,question", [("DEBT_ENROLLED_PROVIDER", "Which company are you enrolled with?"),
                                        ("DEBT_INCOME", "Do you have any monthly income?")])
@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
def test_direct_provider_income_paraphrases_receive_points_in_final_score(cid, question, program):
    md, raw = fixture(program)
    original = TEXT[cid]
    for source in md["timestamp_segments"]:
        if source["text"] == original:
            source["text"] = question
    result = score_program_decisions("Synthetic transfer", md, raw, program=program)
    item = next(c for c in result["criteria"] if c["criterion_id"] == cid.replace("DEBT_", program + "_", 1))
    assert item["status"] == "pass"
    assert item["points_earned"] == item["points"]
    assert result["score"] == 100


def test_verified_question_outside_matcher_vocabulary_is_reviewed_not_deducted():
    item = dict(criterion_id="DEBT_INCOME", status="pass", evidence_verified=True,
                evidence=[{"speaker_role": "agent", "excerpt": "What earnings support you?"}])
    result = resolve(item, [turn("What earnings support you?")], metadata={"transcript_complete": True})
    assert result["status"] == "review_required"
    assert result["points_earned"] is None


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
def test_unsupported_verified_enquiry_stays_pending_in_final_score(program):
    md, raw = fixture(program)
    index = next(i for i, source in enumerate(md["timestamp_segments"])
                 if source["text"] == TEXT["DEBT_INCOME"])
    question = "What earnings support you?"
    md["timestamp_segments"][index]["text"] = question
    cid = program + "_INCOME"
    item = next(item for item in raw["criteria"] if item["criterion_id"] == cid)
    item.update(status="pass", evidence=[{"segment_index": index, "excerpt": question}])
    result = score_program_decisions("Synthetic transfer", md, raw, program=program)
    item = next(item for item in result["criteria"] if item["criterion_id"] == cid)
    assert item["status"] == "review_required"
    assert item["points_earned"] is None


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT"])
def test_or_conjunction_cannot_supply_state_credit(program):
    md, raw = fixture(program)
    for source in md["timestamp_segments"]:
        if source["text"] == TEXT["DEBT_STATE_VERIFIED"]:
            source["text"] = "Are you in or out of a debt relief program?"
    result = score_program_decisions("Synthetic transfer", md, raw, program=program)
    item = next(item for item in result["criteria"]
                if item["criterion_id"] == program + "_STATE_VERIFIED")
    assert item["status"] == "fail"
    assert item["points_earned"] == 0
