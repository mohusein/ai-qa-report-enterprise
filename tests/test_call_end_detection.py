from call_end_detection import detect_call_end


def test_customer_hangs_up_during_introduction():
    result = detect_call_end(
        "Agent: This is America's Resource Center...",
        {"hangup_disposition": "customer hangup", "duration": 8},
    )
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"
    assert result["hangup_party"] == "CUSTOMER"
    assert result["call_duration_seconds"] == 8


def test_customer_hangs_up_halfway_through_qualification():
    result = detect_call_end(
        "Agent: What is your credit card debt? Client: $20,000.",
        {"disconnected_by": "customer"},
    )
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"
    assert result["hangup_confidence"] >= 0.8


def test_completed_call_with_goodbye_is_not_hangup():
    result = detect_call_end(
        "Agent: Thank you for your time. Have a great day.",
        {"call_status": "completed normally"},
    )
    assert result["call_end_reason"] == "COMPLETED"
    assert result["hangup_detected"] is False


def test_agent_disconnect_is_flagged_without_intent_accusation():
    result = detect_call_end("Call ends.", {"disconnected_by": "agent"})
    assert result["call_end_reason"] == "AGENT_HANGUP"
    assert result["hangup_party"] == "AGENT"
    assert result["agent_termination_flag"] == "POSSIBLE_AGENT_TERMINATION"


def test_very_short_call_alone_is_unknown():
    result = detect_call_end("Hello?", {"duration": 3})
    assert result["call_end_reason"] == "UNKNOWN_END_REASON"
    assert result["hangup_party"] == "UNKNOWN"


def test_database_completed_overrides_transcript_cutoff():
    result = detect_call_end(
        "[transcript cut off unexpectedly]", {"termination_reason": "normal clearing"}
    )
    assert result["call_end_reason"] == "COMPLETED"


def test_database_reports_customer_hangup():
    result = detect_call_end("", {"hangup_cause": "customer hung up"})
    assert result["call_end_reason"] == "CUSTOMER_HANGUP"


def test_database_reports_agent_hangup():
    result = detect_call_end("", {"hangup_cause": "agent hangup"})
    assert result["call_end_reason"] == "AGENT_HANGUP"


def test_technical_recording_failure_is_disconnected_not_party_hangup():
    result = detect_call_end(
        "Agent: Hello", {"termination_reason": "recording media failure"}
    )
    assert result["call_end_reason"] == "DISCONNECTED"
    assert result["hangup_party"] == "UNKNOWN"


def test_transcript_refusal_without_metadata_is_only_possible_hangup():
    result = detect_call_end("Customer: Not interested. Stop calling.", {})
    assert result["call_end_reason"] == "POSSIBLE_HANGUP"
    assert result["hangup_party"] == "UNKNOWN"
