"""Timing may affect playback, never earned credit for supported decisions."""
import copy
import math

import pytest

from evidence_timestamps import validate_criterion_evidence


@pytest.mark.parametrize("bounds", [
    {}, {"start": None, "end": None}, {"start": -1, "end": 0},
    {"start": 9, "end": 9}, {"start": 100, "end": 101},
    {"start": math.nan, "end": math.inf}, {"start": "bad", "end": "bad"},
])
def test_missing_or_invalid_times_do_not_block_verified_text(bounds):
    source = [{"text": "I do have a steady income.", "speaker_role": "customer",
               "speaker_id": "synthetic-customer", "ingestion_id": 71, **bounds}]
    before = copy.deepcopy(source)
    result, error = validate_criterion_evidence(
        {"status": "pass", "evidence": "I do have a steady income."}, source, 20,
    )
    assert error is None and result["status"] == "pass"
    assert result["evidence_verified"] is True
    assert result["timestamp_verified"] is False
    assert result["evidence"][0]["speaker_role"] == "customer"
    assert "timestamp" not in result["evidence"][0]
    assert "start_seconds" not in result["evidence"][0]
    assert source == before


def test_plain_transcript_without_source_roles_is_located_but_cannot_authorize_credit():
    result, error = validate_criterion_evidence(
        {"status": "pass", "evidence": "I have a steady income"}, [],
        transcript="Customer: I have a steady income.",
    )
    assert error is None and result["evidence_verified"] is True
    assert result["evidence_source"] == "transcript_text"
    assert result['status'] == 'review_required' and result['role_authority_status'] == 'unresolved'


def test_standard_transfer_grade_continues_without_timestamps():
    from engine import standard_transfer_scoring
    quote = "Hi specialist I have the customer on the line"
    result = standard_transfer_scoring(
        {"criteria": [{"key": "program_overview", "status": "pass", "evidence_verified": True}]},
        True, quote, quote, [{"text": quote, "speaker_role": "agent", "speaker_id": "a", "ingestion_id": 71}],
    )
    assert result["score"] == 100 and not result["review_required"]
    assert "timestamp" not in result["criteria"][0]["timestamp_evidence"][0]


@pytest.mark.parametrize("timed", [True, False])
@pytest.mark.parametrize("reply,expected", [("Yeah.", 7), ("Yeah, but not right now.", 5)])
def test_complete_income_confirmation_earns_all_seven_points(timed, reply, expected):
    from criterion_credit import finalize_question_credit
    from test_live_question_reply_evidence import turns
    source = turns()[2:4]
    source[1]["text"] = reply
    if not timed:
        for turn in source:
            turn.pop("start_seconds")
            turn.pop("end_seconds")
    item, error = validate_criterion_evidence({"criterion_id": "DEBT_INCOME", "status": "pass",
        "points": 7, "points_earned": 5,
        "evidence": [{"excerpt": turn["text"], "segment_index": i} for i, turn in enumerate(source)]}, source, 120)
    assert error is None
    result = finalize_question_credit(item)
    assert result["points_earned"] == expected
    if expected == 7:
        assert result["income_credit_adjustment"]["original_points_earned"] == 5


def test_income_completion_does_not_override_semantic_or_branch_uncertainty():
    from criterion_credit import finalize_question_credit
    from test_live_question_reply_evidence import turns
    source = turns()[2:4]
    item, error = validate_criterion_evidence({"criterion_id": "DEBT_INCOME", "status": "pass",
        "points": 7, "points_earned": 5,
        "evidence": [{"excerpt": turn["text"], "segment_index": i} for i, turn in enumerate(source)]}, source, 120)
    assert error is None
    item["semantic_validation"] = {"supported": False}
    assert finalize_question_credit(item)["points_earned"] == 5


@pytest.mark.parametrize("quote", ["", "invented transcript evidence", "yes"])
def test_missing_invented_and_unanchored_short_evidence_still_require_review(quote):
    result, error = validate_criterion_evidence(
        {"status": "pass", "evidence": quote}, [],
        transcript="Customer: I have a steady income. Yes.",
    )
    assert error and result["status"] == "review_required"


def test_untimed_duplicate_cannot_be_hidden_by_clock_validation():
    quote = "I have a steady income"
    result, error = validate_criterion_evidence(
        {"status": "pass", "evidence": quote},
        [{"text": quote, "start": 1, "end": 2}, {"text": quote}],
    )
    assert error == "excerpt_mismatch"


@pytest.mark.parametrize("bounds", [{}, {"start_seconds": 73}, {"end_seconds": 140}])
def test_question_reply_context_survives_clock_failures(bounds):
    from test_live_question_reply_evidence import turns, item
    source = turns()
    for turn in source:
        if not bounds:
            turn.pop("start_seconds", None)
            turn.pop("end_seconds", None)
    source[1].update(bounds)
    result, error = validate_criterion_evidence(item(source), source, 120)
    assert error is None and result["status"] == "pass"
    assert result["evidence"][1]["question_context"]["excerpt"] == source[0]["text"]
    assert "start_seconds" not in result["evidence"][1]["question_context"]


@pytest.mark.parametrize("program", ["DEBT", "IDRDEBT", "VA", "MAGNOLIA"])
def test_grading_continues_and_awards_full_points_without_times(monkeypatch, program):
    import program_calibration as calibration
    from calibration_profiles import PROFILES
    from test_program_calibrations import response_for, metadata, install_response, COMPLETE_TRANSCRIPT
    install_response(monkeypatch, response_for(PROFILES[program]))
    context = metadata(program)
    for turn in context["timestamp_segments"]:
        turn.pop("start")
        turn.pop("end")
    result = calibration.grade_program_call(COMPLETE_TRANSCRIPT, context)
    assert result["score"] == 100 and result["overall_status"] == "PASS"
    assert not result["review_required"]


@pytest.mark.parametrize("program", ["DEBT", "VA"])
def test_full_pipeline_keeps_plain_transcript_displayable_with_authority_hold(monkeypatch, program):
    import program_calibration as calibration
    from calibration_profiles import PROFILES
    from test_program_calibrations import response_for, metadata, install_response
    install_response(monkeypatch, response_for(PROFILES[program]))
    context = metadata(program)
    transcript = context.pop("timestamp_segments")[0]["text"]
    result = calibration.grade_program_call(transcript, context)
    assert result["score"] is None and result["overall_status"] == "REVIEW_REQUIRED"
    assert any(c.get('evidence_verified') for c in result['criteria'])
    assert any(c.get('role_authority_status') == 'unresolved' for c in result['criteria'])
