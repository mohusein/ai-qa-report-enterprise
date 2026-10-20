from ingestion.worker import resolve_agent_identity


def test_spoken_name_takes_priority_over_metadata():
    result = resolve_agent_identity(
        "Hello, this is Mina Patel with the company.",
        {"metadata_agent_name": "Amina Hassan", "customer_name": "Siobhan Nguyen"},
        {"agent_name": "Mina Patel", "confidence": 90, "evidence": "this is Mina Patel"},
    )
    assert result["agent_name"] == "Mina Patel"
    assert result["agent_name_source"] == "spoken_self_introduction"


def test_customer_cannot_be_used_as_agent():
    result = resolve_agent_identity(
        "Is this Siobhan Nguyen? Yes.",
        {"metadata_agent_name": "Amina Hassan", "customer_name": "Siobhan Nguyen"},
        {"agent_name": "Siobhan Nguyen", "confidence": 99, "evidence": "Siobhan Nguyen"},
    )
    assert result["agent_name"] == "Amina Hassan"
    assert result["agent_name_source"] == "vicidial_full_name_fallback"
    assert result["spoken_agent_name"] is None


def test_username_fallback_is_low_confidence_and_unknown_is_safe():
    username = resolve_agent_identity("hello", {"agent_username": "ahassan"})
    assert username["agent_name_source"] == "username_fallback"
    assert username["agent_name_confidence"] < 50
    assert resolve_agent_identity("hello", {})["agent_name_source"] == "unknown"
