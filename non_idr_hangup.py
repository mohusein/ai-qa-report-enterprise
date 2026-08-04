"""Metadata-first call-end detection for confirmed non-IDR calls only."""
from __future__ import annotations

import re


END_REASONS = {
    "COMPLETED", "CUSTOMER_HANGUP", "AGENT_HANGUP", "DISCONNECTED",
    "POSSIBLE_HANGUP", "UNKNOWN_END_REASON",
}

PRIMARY_METADATA_KEYS = (
    "hangup_disposition", "hangup_cause", "termination_reason", "call_status",
)
PARTY_METADATA_KEYS = (
    "disconnected_by", "hangup_party", "hangup_source", "hangup",
)


def _first_metadata(metadata: dict, keys: tuple[str, ...]):
    for key in keys:
        value = metadata.get(key)
        if value not in (None, ""):
            return key, str(value).strip()
    return None, ""


def _party(value: str) -> str:
    normalized = value.casefold()
    if re.search(r"\b(customer|client|lead|callee|remote)\b", normalized):
        return "CUSTOMER"
    if re.search(r"\b(agent|user|operator|advisor|caller)\b", normalized):
        return "AGENT"
    return "UNKNOWN"


def _duration(metadata: dict) -> int | None:
    try:
        value = metadata.get("duration")
        return max(0, round(float(value))) if value is not None else None
    except (TypeError, ValueError):
        return None


def detect_non_idr_call_end(transcript: str, metadata: dict | None = None) -> dict:
    """Determine why a non-IDR call ended without blaming a party by inference."""
    metadata = metadata or {}
    duration = _duration(metadata)
    primary_key, primary_value = _first_metadata(metadata, PRIMARY_METADATA_KEYS)
    party_key, party_value = _first_metadata(metadata, PARTY_METADATA_KEYS)
    combined = f"{primary_value} {party_value}".strip().casefold()
    reliable_party = _party(f"{party_value} {primary_value}")

    reason = "UNKNOWN_END_REASON"
    detected = False
    party = "UNKNOWN"
    confidence = 0.15
    evidence = []

    if primary_value:
        evidence.append(f"telephony {primary_key}={primary_value}")
    if party_value:
        evidence.append(f"telephony {party_key}={party_value}")

    technical = bool(re.search(
        r"network|carrier|technical|recording|media|audio|connection.*(?:lost|fail)|"
        r"dropped|disconnected|channel failure|timeout", combined, re.I
    ))
    normal = bool(re.search(
        r"completed|normal clearing|normal completion|answered.*complete|success", combined, re.I
    ))
    explicit_hangup = bool(re.search(
        r"hangup|hung up|disconnect(?:ed)? by|party disconnect", combined, re.I
    ))

    if technical:
        reason, detected, confidence = "DISCONNECTED", True, 0.93
    elif normal:
        reason, detected, confidence = "COMPLETED", False, 0.96
    elif explicit_hangup and reliable_party == "CUSTOMER":
        reason, detected, party, confidence = "CUSTOMER_HANGUP", True, "CUSTOMER", 0.98
    elif explicit_hangup and reliable_party == "AGENT":
        reason, detected, party, confidence = "AGENT_HANGUP", True, "AGENT", 0.98
    elif reliable_party == "CUSTOMER" and party_value:
        reason, detected, party, confidence = "CUSTOMER_HANGUP", True, "CUSTOMER", 0.95
    elif reliable_party == "AGENT" and party_value:
        reason, detected, party, confidence = "AGENT_HANGUP", True, "AGENT", 0.95
    elif primary_value or party_value:
        reason, confidence = "UNKNOWN_END_REASON", 0.45
    else:
        goodbye = bool(re.search(
            r"\b(?:goodbye|have a (?:good|great) day|thank you for your time|take care)\b",
            transcript or "", re.I,
        ))
        refusal = bool(re.search(
            r"\b(?:not interested|stop calling|take me off (?:the|your) list|do not call)\b",
            transcript or "", re.I,
        ))
        technical_transcript = bool(
            metadata.get("recording_incomplete") is True
            or metadata.get("transcript_complete") is False
            or re.search(r"\[(?:audio|recording|transcript).*(?:cut|fail|incomplete)", transcript or "", re.I)
        )
        if goodbye:
            reason, confidence = "COMPLETED", 0.65
            evidence.append("transcript contains a normal closing")
        elif technical_transcript:
            reason, detected, confidence = "DISCONNECTED", True, 0.65
            evidence.append("recording/transcript is marked technically incomplete")
        elif refusal:
            reason, detected, confidence = "POSSIBLE_HANGUP", True, 0.5
            evidence.append("transcript contains a refusal near the call ending")
        # Duration is retained but never used by itself to infer a hangup.

    if reason in {"DISCONNECTED", "POSSIBLE_HANGUP", "UNKNOWN_END_REASON"}:
        party = "UNKNOWN"
    return {
        "call_end_reason": reason,
        "hangup_detected": detected,
        "hangup_party": party,
        "hangup_confidence": confidence,
        "hangup_evidence": evidence,
        "last_completed_script_step": None,
        "call_duration_seconds": duration,
        "agent_termination_flag": (
            "POSSIBLE_AGENT_TERMINATION" if reason == "AGENT_HANGUP" else None
        ),
    }
