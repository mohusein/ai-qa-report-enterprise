from engine import (
    apply_inbound_transfer_exemptions,
    transcript_confirms_inbound_transfer,
    verified_idr_agent,
)
from rubric import score_criteria


def _criteria(status="fail"):
    return [
        {"key": "recording_disclosure", "status": status, "evidence": "", "rationale": "missing"},
        {"key": "client_verification", "status": status, "evidence": "", "rationale": "missing"},
        {"key": "setting_agenda", "status": status, "evidence": "", "rationale": "missing"},
    ]


def test_confirmed_inbound_transfer_exempts_disclosure_and_name_verification():
    adjusted = apply_inbound_transfer_exemptions(
        _criteria(),
        {"transfer_received": True, "inbound_call": True, "is_idr_agent": True},
    )
    by_key = {item["key"]: item for item in adjusted}

    assert by_key["recording_disclosure"]["status"] == "not_applicable"
    assert by_key["client_verification"]["status"] == "not_applicable"
    assert "confirmed inbound transfer" in by_key["client_verification"]["rationale"]
    assert by_key["setting_agenda"]["status"] == "fail"

    baseline = score_criteria(_criteria(), "")
    scored = score_criteria(adjusted, "")
    scored_by_key = {item["key"]: item for item in scored["criteria"]}
    assert scored_by_key["recording_disclosure"]["status"] == "not_applicable"
    assert scored_by_key["client_verification"]["status"] == "not_applicable"
    assert scored_by_key["recording_disclosure"]["points_earned"] == 0
    assert scored_by_key["client_verification"]["points_earned"] == 0
    assert scored["points_available"] == baseline["points_available"] - 6


def test_ordinary_inbound_call_keeps_both_requirements():
    original = _criteria()
    adjusted = apply_inbound_transfer_exemptions(
        original,
        {"transfer_received": False, "inbound_call": True},
    )
    assert adjusted is original


def test_outbound_transfer_flag_does_not_trigger_inbound_exemption():
    original = _criteria()
    adjusted = apply_inbound_transfer_exemptions(
        original,
        {"transfer_received": True, "inbound_call": False, "call_direction": "outbound"},
    )
    assert adjusted is original


def test_transcript_recognized_inbound_transfer_triggers_exemption_without_metadata():
    adjusted = apply_inbound_transfer_exemptions(
        _criteria(),
        {"recognized_inbound_transfer": True, "is_idr_agent": True},
    )
    by_key = {item["key"]: item for item in adjusted}
    assert by_key["recording_disclosure"]["status"] == "not_applicable"
    assert by_key["client_verification"]["status"] == "not_applicable"


def test_transcript_recognition_requires_exact_transfer_quote():
    transcript = "The prior agent said: I am transferring you to our debt specialist now."
    recognized, evidence = transcript_confirms_inbound_transfer(
        {
            "inbound_transfer_received": True,
            "inbound_transfer_evidence": "I am transferring you to our debt specialist now.",
        },
        transcript,
    )
    assert recognized is True
    assert evidence

    recognized, evidence = transcript_confirms_inbound_transfer(
        {
            "inbound_transfer_received": True,
            "inbound_transfer_evidence": "Invented handoff quote that is not present",
        },
        transcript,
    )
    assert recognized is False
    assert evidence == ""


def test_non_idr_inbound_transfer_keeps_both_requirements():
    original = _criteria()
    adjusted = apply_inbound_transfer_exemptions(
        original,
        {"recognized_inbound_transfer": True, "is_idr_agent": False},
    )
    assert adjusted is original


def test_verified_iconic_company_identifies_idr_agent():
    transcript = "Hello, this is Jordan with Iconic Debt Relief."
    assert verified_idr_agent(
        {},
        {
            "agent_name": "Jordan",
            "agent_company_evidence": "this is Jordan with Iconic Debt Relief",
        },
        transcript,
    ) is True
    assert verified_idr_agent(
        {},
        {"agent_company_evidence": "this is Jordan with Another Company"},
        transcript,
    ) is False
