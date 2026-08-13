from non_idr_outcomes import (
    apply_outcome_reachability, determine_non_idr_outcome,
    non_idr_agent_outcome_metrics,
)


def scoring(steps=0, score=80):
    criteria = []
    for index in range(5):
        passed = index < steps
        criteria.append({
            "key": f"step_{index + 1}",
            "status": "pass" if passed else "fail",
            "evidence_verified": passed,
        })
    return {"criteria": criteria, "score": score}


def call_end(reason="COMPLETED", confidence=0.9):
    return {
        "call_end_reason": reason, "hangup_confidence": confidence,
        "hangup_detected": reason != "COMPLETED", "hangup_party": "UNKNOWN",
        "hangup_evidence": [], "call_duration_seconds": 15,
    }


def test_confirmed_customer_hangup_is_not_gradable():
    result = determine_non_idr_outcome(
        "DEBT", "Agent: Hello\nCustomer: Not interested.", {},
        call_end("CUSTOMER_HANGUP"), scoring(1),
    )
    assert (result["qa_outcome"], result["non_gradable_reason"]) == (
        "NOT_GRADABLE", "CUSTOMER_HANGUP"
    )


def test_customer_hangup_after_minimum_steps_is_still_not_gradable():
    original = scoring(5, 100)
    outcome = determine_non_idr_outcome(
        "DEBT", "Agent: We covered every question.\nCustomer: Goodbye.", {},
        call_end("CUSTOMER_HANGUP"), original,
    )
    updated = apply_outcome_reachability(original, outcome)
    assert outcome["qa_outcome"] == "NOT_GRADABLE"
    assert outcome["non_gradable_reason"] == "CUSTOMER_HANGUP"
    assert outcome["gradable"] is False
    assert updated["score"] is None
    assert updated["points_earned"] is None
    assert updated["points_available"] is None


def test_two_agent_transfer_is_not_gradable_regardless_of_score():
    original = scoring(5, 100)
    outcome = determine_non_idr_outcome(
        "VA", "Agent: Sending you the call.\nAgent: I have it.",
        {"two_agent_conversation": True}, call_end(), original,
    )
    updated = apply_outcome_reachability(original, outcome)
    assert outcome["qa_outcome"] == "NOT_GRADABLE"
    assert outcome["non_gradable_reason"] == "TWO_AGENT_CONVERSATION"
    assert updated["score"] is None


def test_short_unknown_termination_needs_review():
    result = determine_non_idr_outcome(
        "VA", "Agent: Hello\nCustomer: Yes", {},
        call_end("UNKNOWN_END_REASON", 0.2), scoring(0),
    )
    assert result["qa_outcome"] == "NEEDS_REVIEW"
    assert result["non_gradable_reason"] == "UNKNOWN_TERMINATION"


def test_voicemail_wrong_number_and_technical_disconnect():
    cases = [
        ("Please leave a message after the tone", {}, call_end(), "VOICEMAIL_OR_ANSWERING_MACHINE"),
        ("Agent: May I speak to Sam?\nCustomer: Wrong number", {}, call_end(), "WRONG_NUMBER"),
        ("Agent: Hello\nCustomer: Yes", {}, call_end("DISCONNECTED"), "TECHNICAL_DISCONNECTION"),
    ]
    for transcript, metadata, ended, expected in cases:
        result = determine_non_idr_outcome("MAGVA", transcript, metadata, ended, scoring())
        assert result["qa_outcome"] == "NOT_GRADABLE"
        assert result["non_gradable_reason"] == expected


def test_silent_audio_is_not_gradable():
    result = determine_non_idr_outcome("DEBT", "[silence]", {}, call_end(), scoring())
    assert result["non_gradable_reason"] == "UNUSABLE_AUDIO"


def test_duration_alone_does_not_make_completed_script_ungradable():
    result = determine_non_idr_outcome(
        "DEBT", "Agent: Hello\nCustomer: Yes, I need help and can answer your questions.",
        {}, call_end(), scoring(3, 90),
    )
    assert result["qa_outcome"] == "PASS"
    assert result["gradable"] is True


def test_long_but_insufficient_conversation_is_not_gradable():
    ended = call_end()
    ended["call_duration_seconds"] = 900
    result = determine_non_idr_outcome("VA", "Agent: Hello there", {}, ended, scoring())
    assert result["non_gradable_reason"] == "INSUFFICIENT_CONVERSATION"


def test_completed_live_call_with_missed_steps_fails():
    transcript = (
        "Agent: Hello, I would like to explain the program and ask some questions.\n"
        "Customer: Yes, please continue because I would like to understand my options."
    )
    result = determine_non_idr_outcome("VA", transcript, {}, call_end(), scoring(1, 25))
    assert result["qa_outcome"] == "FAIL"
    assert result["gradable"] is True


def test_questions_after_termination_are_not_reached():
    outcome = determine_non_idr_outcome(
        "DEBT", "Agent: Hello\nCustomer: Not interested", {},
        call_end("CUSTOMER_HANGUP"), scoring(1),
    )
    result = apply_outcome_reachability(scoring(1), outcome)
    assert result["criteria"][0]["status"] == "pass"
    assert all(item["status"] == "NOT_REACHED" for item in result["criteria"][1:])
    assert result["score"] is None


def test_non_gradable_and_review_calls_are_excluded_from_metrics():
    metrics = non_idr_agent_outcome_metrics([
        {"qa_outcome": "PASS", "gradable": 1},
        {"qa_outcome": "FAIL", "gradable": 1},
        {"qa_outcome": "NOT_GRADABLE", "gradable": 0},
        {"qa_outcome": "NEEDS_REVIEW", "gradable": 0},
    ])
    assert metrics == {
        "gradable_calls": 2, "passed_calls": 1,
        "pass_rate": 50.0, "excluded_calls": 2,
    }
