from non_idr_hangup import detect_non_idr_call_end
from non_idr_rubrics import apply_hangup_reachability, score_script


def test_customer_hangs_up_during_introduction():
    result = detect_non_idr_call_end(
        "Agent: This is America's Resource Center...",
        {"hangup_disposition": "customer hangup", "duration": 8},
    )
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"
    assert result["hangup_party"] == "CUSTOMER"
    assert result["call_duration_seconds"] == 8


def test_customer_hangs_up_halfway_through_qualification():
    result = detect_non_idr_call_end(
        "Agent: What is your credit card debt? Client: $20,000.",
        {"disconnected_by": "customer"},
    )
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"
    assert result["hangup_confidence"] >= 0.8


def test_completed_call_with_goodbye_is_not_hangup():
    result = detect_non_idr_call_end(
        "Agent: Thank you for your time. Have a great day.",
        {"call_status": "completed normally"},
    )
    assert result["call_end_reason"] == "COMPLETED"
    assert result["hangup_detected"] is False


def test_agent_disconnect_is_flagged_without_intent_accusation():
    result = detect_non_idr_call_end("Call ends.", {"disconnected_by": "agent"})
    assert result["call_end_reason"] == "AGENT_HANGUP"
    assert result["hangup_party"] == "AGENT"
    assert result["agent_termination_flag"] == "POSSIBLE_AGENT_TERMINATION"


def test_very_short_call_alone_is_unknown():
    result = detect_non_idr_call_end("Hello?", {"duration": 3})
    assert result["call_end_reason"] == "UNKNOWN_END_REASON"
    assert result["hangup_party"] == "UNKNOWN"


def test_database_completed_overrides_transcript_cutoff():
    result = detect_non_idr_call_end(
        "[transcript cut off unexpectedly]", {"termination_reason": "normal clearing"}
    )
    assert result["call_end_reason"] == "COMPLETED"


def test_database_reports_customer_hangup():
    result = detect_non_idr_call_end("", {"hangup_cause": "customer hung up"})
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"


def test_database_reports_agent_hangup():
    result = detect_non_idr_call_end("", {"hangup_cause": "agent hangup"})
    assert result["call_end_reason"] == "AGENT_HANGUP"


def test_technical_recording_failure_is_disconnected_not_party_hangup():
    result = detect_non_idr_call_end(
        "Agent: Hello", {"termination_reason": "recording media failure"}
    )
    assert result["call_end_reason"] == "DISCONNECTED"
    assert result["hangup_party"] == "UNKNOWN"


def test_questions_after_customer_hangup_are_not_reached():
    transcript = (
        "Agent: This is America's Resource Center on a recorded line. "
        "Agent: Are you still living in Arizona? Client: Yes."
    )
    raw = [
        {"key": "intro", "status": "pass",
         "evidence": "This is America's Resource Center on a recorded line."},
        {"key": "state", "status": "pass",
         "evidence": "Are you still living in Arizona?"},
    ]
    scoring = score_script("DEBT", raw, transcript)
    call_end = detect_non_idr_call_end(transcript, {"disconnected_by": "customer"})
    adjusted = apply_hangup_reachability("DEBT", scoring, call_end)
    later = next(item for item in adjusted["criteria"] if item["key"] == "benefits")
    assert later["status"] == "NOT_REACHED_CUSTOMER_HANGUP"
    assert adjusted["last_completed_script_step"] == "state"


def test_required_opening_missed_before_hangup_still_fails():
    scoring = score_script("VA", [], "Client: Hello?")
    call_end = detect_non_idr_call_end(
        "Client: Hello?", {"hangup_disposition": "customer hangup"}
    )
    adjusted = apply_hangup_reachability("VA", scoring, call_end)
    assert adjusted["criteria"][0]["key"] == "intro"
    assert adjusted["criteria"][0]["status"] == "fail"
    assert adjusted["criteria"][1]["status"] == "NOT_REACHED_CUSTOMER_HANGUP"


def test_transcript_refusal_without_metadata_is_only_possible_hangup():
    result = detect_non_idr_call_end("Customer: Not interested. Stop calling.", {})
    assert result["call_end_reason"] == "POSSIBLE_HANGUP"
    assert result["hangup_party"] == "UNKNOWN"
