import json
from types import SimpleNamespace

import pytest

from calibration_profiles import PROFILES
import program_calibration as calibration


def test_incidental_voicemail_wording_late_in_call_is_not_voicemail():
    transcript = (
        "Agent: Thanks for calling. "
        + "We discussed the accounts and completed enrollment. " * 80
        + "Agent: If I am on another call, leave me a voicemail. Customer: Thank you."
    )
    assert calibration.classify_call_type(transcript, {}, {}) == "COMPLETE_CALL"


def response_for(profile, *, fail=None, partial=None):
    criteria = []
    for item in profile.criteria:
        status = "fail" if item.criterion_id == fail else "partial" if item.criterion_id == partial else "pass"
        criteria.append({
            "criterion_id": item.criterion_id, "status": status,
            # These model decisions exercise scoring, not semantic inference.
            "evidence": "complete connected customer conversation" if status != "fail" else "The agent gave an incorrect answer",
            "timestamp": "00:00:01", "rationale": "test",
        })
    if profile.program == "DEBT" and fail != "DEBT_STATE_VERIFIED":
        state = next(x for x in criteria if x['criterion_id'] == 'DEBT_STATE_VERIFIED')
        state['evidence'] = [{'excerpt': "You're still living in New York, correct?", 'segment_index': 2},
                             {'excerpt': 'Yes.', 'segment_index': 3}]
    content = json.dumps({"criteria": criteria, "summary": "test result", "branch_answers": {
        "current_enrollment": {"value": "no", "evidence": [{"excerpt": "I am not currently enrolled in a debt relief program", "segment_index": 1}]},
        "payment_status": {"value": "behind", "evidence": [{"excerpt": "I am behind on my payments", "segment_index": 1}]},
    }})
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def install_response(monkeypatch, response):
    create = lambda **kwargs: response
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(calibration, "get_openai_client", lambda: client)
    monkeypatch.setattr(calibration, "detect_call_end", lambda *_: {
        "call_end_reason": "COMPLETED", "hangup_party": None,
    })


def metadata(program):
    return {
        "database_program": program, "duration": 300, "audio_usable": True,
        "timestamp_source": "stored_whisper_segments",
        "timestamp_segments": [{
            "start": 1.25, "end": 18.75, "speaker": "UNKNOWN",
            "text": (
                "yes this is a complete connected customer conversation. I am not currently enrolled in a debt relief program. I am behind on my payments. "
                "The agent gave an incorrect answer."
            ),
        }, {
            "start": 20, "end": 24, "speaker": "Customer", "speaker_role": "customer",
            "speaker_id": "customer", "recording_id": "fixture", "ingestion_id": 1,
            "text": "I am not currently enrolled in a debt relief program. I am behind on my payments.",
        }, *([{'start':25, 'end':27, 'text': "You're still living in New York, correct?",
            'speaker_role':'agent','speaker_id':'agent','recording_id':'fixture','ingestion_id':1},
           {'start':28, 'end':29, 'text':'Yes.', 'speaker_role':'customer',
            'speaker_id':'customer','recording_id':'fixture','ingestion_id':1}] if program == 'DEBT' else [])],
    }


COMPLETE_TRANSCRIPT = "yes this is a complete connected customer conversation"


@pytest.mark.parametrize(
    "program,criterion_id",
    [(program, criterion.criterion_id) for program, profile in PROFILES.items()
     for criterion in profile.criteria if criterion.severity == "critical"],
)
def test_critical_label_cannot_override_numeric_score(monkeypatch, program, criterion_id):
    profile = PROFILES[program]
    install_response(monkeypatch, response_for(profile, fail=criterion_id))
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata(program))
    criterion = next(x for x in profile.criteria if x.criterion_id == criterion_id)
    if program == 'DEBT' and criterion_id == 'DEBT_STATE_VERIFIED':
        state = next(x for x in result['criteria'] if x['criterion_id'] == criterion_id)
        assert state['status'] == 'review_required' and state['points_earned'] is None
        assert state['rule_validation']['code'] == 'state_confirmation_unresolved'
        assert result['score'] is None
        return  # A generic adverse quote cannot establish a state-verification failure.
    excluded_by_verified_branch = next(x for x in result['criteria'] if x['criterion_id'] == criterion_id)['status'] == 'not_applicable'
    expected = "FAIL" if program == "MAGNOLIA" and criterion.approved_auto_fail else (
        "PASS" if result["score"] > 50 else "FAIL"
    )
    assert result["overall_status"] == expected
    assert result["pass_rate_credit"] is (expected == "PASS")
    if excluded_by_verified_branch:
        assert not result["critical_failures"]
        assert next(x for x in result["criteria"] if x["criterion_id"] == criterion_id)["status"] == "not_applicable"
    elif not (program == "MAGNOLIA" and criterion.conditional):
        assert [x["criterion_id"] for x in result["critical_failures"]] == [criterion_id]
    assert result["rubric_version"] == profile.version
    if excluded_by_verified_branch:
        assert result["score"] == 100
    elif criterion.points == 0 or (program == "MAGNOLIA" and criterion.conditional and not result["critical_failures"]):
        assert result["score"] == 100
    else:
        assert 0 <= result["score"] < 100


@pytest.mark.parametrize(
    "program", [
        program for program, profile in PROFILES.items()
        if any(criterion.severity == "coaching" for criterion in profile.criteria)
    ],
)
def test_coaching_issue_is_partial_pass_and_gets_pass_credit(monkeypatch, program):
    profile = PROFILES[program]
    coaching = next(x for x in profile.criteria if x.severity == "coaching")
    install_response(monkeypatch, response_for(profile, partial=coaching.criterion_id))
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata(program))
    assert result["overall_status"] == "PASS"
    assert result["pass_rate_credit"] is True
    if result["coaching_issues"]:
        assert result["coaching_issues"][0]["criterion_id"] == coaching.criterion_id
    if result["coaching_issues"]:
        assert 0 < result["score"] < 100
    else:
        assert result["score"] == 100


@pytest.mark.parametrize("program", PROFILES)
def test_complete_passing_calibration_has_numeric_score(monkeypatch, program):
    install_response(monkeypatch, response_for(PROFILES[program]))
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata(program))
    assert result["overall_status"] == "PASS"
    assert result["score"] == 100
    assert "Weighted" in result["score_basis"]


def test_metadata_routing_precedes_transcript_inference(monkeypatch):
    install_response(monkeypatch, response_for(PROFILES["VA"]))
    result = calibration.grade_program_call(
        "yes Magnolia Bank America's Resource Center complete customer conversation", metadata("VA")
    )
    assert result["program"] == "VA"


def test_unknown_program_requires_review_without_model(monkeypatch):
    monkeypatch.setattr(calibration, "get_openai_client", lambda: pytest.fail("model called"))
    result = calibration.grade_program_call("ordinary conversation without program evidence", {})
    assert result["program"] == "UNKNOWN"
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["pass_rate_credit"] is None


@pytest.mark.parametrize("text,call_type", [
    ("Please leave a message after the beep", "VOICEMAIL"),
    ("You have the wrong number", "WRONG_NUMBER"),
    ("[dead air]", "DEAD_AIR"),
])
def test_non_gradeable_call_types_do_not_invoke_model(monkeypatch, text, call_type):
    monkeypatch.setattr(calibration, "get_openai_client", lambda: pytest.fail("model called"))
    result = calibration.grade_program_call(text, metadata("DEBT"))
    assert result["call_type"] == call_type
    assert result["overall_status"] == "NON_GRADABLE"
    assert result["score"] is None


def test_completed_transfer_outranks_callback_contingency(monkeypatch):
    install_response(monkeypatch, response_for(PROFILES["DEBT"]))
    transcript = (
        "If the call drops, my callback number is 555-0100. "
        "The agent gave an incorrect answer. Hi specialist, I got Christine on the line here. "
        "Hey Christine, can you hear me? My name is Pete. "
        "complete connected customer conversation"
    )
    result = calibration.grade_program_call(transcript, metadata("DEBT"))
    assert result["call_type"] == "COMPLETE_CALL"
    # This classification fixture has no located agent qualification questions.
    # Transfer classification permits grading but cannot invent enquiry credit.
    assert result["overall_status"] == "FAIL"
    assert not result["review_flags"]
    assert result["is_gradable"] is True


def test_callback_without_completed_transfer_remains_not_applicable(monkeypatch):
    monkeypatch.setattr(calibration, "get_openai_client", lambda: pytest.fail("model called"))
    result = calibration.grade_program_call(
        "Please call me back later about the debt relief program.", metadata("DEBT")
    )
    assert result["call_type"] == "CALLBACK_REQUEST"
    assert result["overall_status"] == "NON_GRADABLE"
    assert result["score"] is None


@pytest.mark.parametrize("program,criterion_id", [
    (program, criterion.criterion_id)
    for program, profile in PROFILES.items()
    for criterion in profile.criteria
    if criterion.criterion_id.endswith("TRANSFER_CONSENT")
])
def test_unresolved_transfer_consent_is_not_overridden_by_announcement(monkeypatch, program, criterion_id):
    response = response_for(PROFILES[program])
    payload = json.loads(response.choices[0].message.content)
    item = next(x for x in payload["criteria"] if x["criterion_id"] == criterion_id)
    item.update(status="review_required", evidence="", rationale="No explicit yes")
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    result = calibration.grade_program_call(
        "My next step is to bring the specialist on to go over your options. "
        "complete connected customer conversation",
        metadata(program),
    )
    consent = next(x for x in result["criteria"] if x["criterion_id"] == criterion_id)
    assert consent["status"] == "review_required"
    assert consent["evidence_verified"] is False
    assert result["score"] is None


def test_uncertain_wording_does_not_override_verified_branch_answers(monkeypatch):
    install_response(monkeypatch, response_for(PROFILES["DEBT"]))
    result = calibration.grade_program_call("yes, around that amount", metadata("DEBT"))
    assert result["score"] == 100
    assert result["overall_status"] == "PASS"
    assert not result["review_flags"]


def test_clarified_uncertain_answer_can_pass(monkeypatch):
    install_response(monkeypatch, response_for(PROFILES["DEBT"]))
    result = calibration.grade_program_call(
        "maybe around that amount. Is it safe to say ten thousand? yes. complete connected customer conversation", metadata("DEBT")
    )
    assert result["overall_status"] == "PASS"
    assert result["pass_rate_credit"] is True


def test_profile_ids_are_globally_unique_and_versioned():
    ids = [c.criterion_id for profile in PROFILES.values() for c in profile.criteria]
    assert len(ids) == len(set(ids))
    assert all(profile.version and profile.source_name for profile in PROFILES.values())


def test_debt_profile_is_consumer_relief_type_29_replacement():
    profile = PROFILES["DEBT"]
    ids = {criterion.criterion_id for criterion in profile.criteria}
    assert profile.source_name == "Consumer Relief Group DEBT Script (type 29)"
    assert profile.version == "DEBT-CONSUMER-RELIEF-2026-10-23-v7-question-credit"
    assert {
        "DEBT_INTRO_IDENTITY", "DEBT_STATE_VERIFIED", "DEBT_CURRENT_ENROLLMENT",
        "DEBT_COMPARE_INTEREST", "DEBT_CREDIT_CARD_AMOUNT",
        "DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_PAYMENT_STATUS",
        "DEBT_MONTHS_BEHIND", "DEBT_INCOME", "DEBT_EMAIL",
    } <= ids
    assert "DEBT_CALLBACK_NUMBER" not in ids
    assert "DEBT_WARM_HANDOFF" not in ids


def test_structured_status_and_version_are_persisted(tmp_path, monkeypatch):
    import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "calibration.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(conn, "call-cal", {}, "transcript", {
        "program": "DEBT", "loan_type": "Debt", "overall_status": "PARTIAL_PASS",
        "pass_rate_credit": True, "score": 75, "rubric_version": "DEBT-v1",
    })
    row = conn.execute(
        "SELECT calibration_program,overall_status,pass_rate_credit,rubric_version "
        "FROM CallEvaluations WHERE call_uuid='call-cal'"
    ).fetchone()
    conn.close()
    assert tuple(row) == ("DEBT", "PASS", 1, "DEBT-v1")


def test_malformed_grading_response_raises_instead_of_silent_review(monkeypatch):
    response = SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=json.dumps({"summary": "missing criteria"}))
    )])
    install_response(monkeypatch, response)
    with pytest.raises(ValueError, match="criteria array"):
        calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata("DEBT"))


def test_grading_failure_has_explicit_safe_reason():
    result = calibration.grading_failure_result(
        COMPLETE_TRANSCRIPT, metadata("DEBT"), ValueError("private provider detail")
    )
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["grading_status"] == "REVIEW_REQUIRED"
    assert result["review_reason"] == "Grading failed: ValueError"
    assert "private provider detail" not in result["processing_error"]


def test_unverifiable_positive_evidence_forces_review_after_retry(monkeypatch):
    response = response_for(PROFILES["DEBT"])
    payload = json.loads(response.choices[0].message.content)
    payload["criteria"][0]["evidence"] = "a paraphrase that is not in the transcript"
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata("DEBT"))
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["criteria"][0]["evidence_verified"] is not True
    assert result["criteria"][0]["evidence_validation_warning"]


def test_unverifiable_adverse_label_requires_review(monkeypatch):
    profile = PROFILES["DEBT"]
    critical = next(item for item in profile.criteria if item.severity == "critical")
    response = response_for(profile, fail=critical.criterion_id)
    payload = json.loads(response.choices[0].message.content)
    target = next(x for x in payload["criteria"] if x["criterion_id"] == critical.criterion_id)
    target["evidence"] = "invented adverse evidence"
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata("DEBT"))
    assert result["score"] is None
    assert result["overall_status"] == "REVIEW_REQUIRED"


def test_missing_debt_branch_answers_require_review(monkeypatch):
    response = response_for(PROFILES["DEBT"])
    payload = json.loads(response.choices[0].message.content)
    del payload["branch_answers"]
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata("DEBT"))
    assert result["score"] is None
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert any("branch answer" in item["rationale"] for item in result["review_flags"])


def test_unsupported_omission_cannot_become_a_numeric_failure(monkeypatch):
    response = response_for(PROFILES["VA"], fail="VA_RECORDED_LINE")
    payload = json.loads(response.choices[0].message.content)
    payload["criteria"][0]["evidence"] = ""
    response.choices[0].message.content = json.dumps(payload)
    install_response(monkeypatch, response)
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, metadata("VA"))
    assert result["score"] is None
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["criteria"][0]["evidence_validation_warning"]
