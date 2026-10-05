"""Conservative metadata-first call-end detection for active programs."""
from __future__ import annotations

import math
import re
from typing import Any

END_REASONS: set[str] = {
    "COMPLETED", "CUSTOMER_HANGUP", "AGENT_HANGUP", "DISCONNECTED",
    "POSSIBLE_HANGUP", "UNKNOWN_END_REASON",
}
PRIMARY_METADATA_KEYS: tuple[str, ...] = (
    "hangup_disposition", "hangup_cause", "termination_reason", "call_status",
)
PARTY_METADATA_KEYS: tuple[str, ...] = (
    "disconnected_by", "hangup_party", "hangup_source", "hangup",
)


def _first_metadata(metadata: dict, keys: tuple[str, ...]) -> tuple[str | None, str]:
    for key in keys:
        value: Any = metadata.get(key)
        if value is not None:
            text: str = str(value).strip()
            if text:
                return key, text
    return None, ""


def _party(value: str) -> str:
    """Recognize explicit roles; caller/callee depend on call direction."""
    customer: bool = bool(re.search(r"\b(?:customer|client|lead|homeowner)\b", value, re.I))
    agent: bool = bool(re.search(r"\b(?:agent|user|operator|advisor)\b", value, re.I))
    if customer == agent:
        return "UNKNOWN"
    return "CUSTOMER" if customer else "AGENT"


def _duration(metadata: dict) -> int | None:
    raw: Any = metadata.get("duration")
    if raw is None:
        raw = metadata.get("audio_duration_seconds")
    try:
        value: float = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return round(value)


def detect_call_end(transcript: str, metadata: dict | None = None) -> dict:
    """Report supported end events without inferring premature termination."""
    metadata = metadata or {}
    duration: int | None = _duration(metadata)
    evidence: list[str] = []
    primary_values: list[str] = []
    party_values: list[str] = []

    for key in PRIMARY_METADATA_KEYS + PARTY_METADATA_KEYS:
        raw: Any = metadata.get(key)
        value: str = str(raw).strip() if raw is not None else ""
        if not value:
            continue
        evidence.append(f"telephony {key}={value}")
        if key in PRIMARY_METADATA_KEYS:
            primary_values.append(value)
        else:
            party_values.append(value)

    primary: str = " ".join(primary_values)
    combined: str = " ".join(primary_values + party_values)
    roles: set[str] = {
        _party(value) for value in primary_values + party_values
        if _party(value) != "UNKNOWN"
    }
    reliable_party: str = next(iter(roles)) if len(roles) == 1 else "UNKNOWN"

    technical: bool = bool(re.search(
        r"\b(?:network|carrier|channel|media|connection)\s+(?:failure|failed|lost|error)\b|"
        r"\b(?:technical failure|connection lost|call dropped|network timeout)\b",
        combined, re.I,
    ))
    completed: bool = bool(re.search(
        r"\b(?:completed|normal clearing|normal completion|success(?:ful)?)\b",
        primary, re.I,
    ))
    explicit_hangup: bool = bool(re.search(
        r"\b(?:customer|client|lead|homeowner|agent|user|operator|advisor)[ _-]+"
        r"(?:hangup|hung[ _-]+up|disconnect(?:ed)?)\b|"
        r"\b(?:hangup|hung[ _-]+up|disconnect(?:ed)?[ _-]+by|party[ _-]+disconnect)\b",
        combined, re.I,
    ))
    incomplete: bool = (
        metadata.get("recording_incomplete") is True
        or metadata.get("transcript_complete") is False
        or metadata.get("audio_usable") is False
    )
    reason: str = "UNKNOWN_END_REASON"
    detected: bool = False
    party: str = "UNKNOWN"
    confidence: float = 0.15

    if technical and completed:
        confidence = 0.45
        evidence.append("Conflicting technical-failure and completion metadata.")
    elif technical:
        reason = "DISCONNECTED"
        detected = True
        confidence = 0.93
    elif completed:
        # A party may disconnect after a normal ending; that is not premature.
        reason = "COMPLETED"
        confidence = 0.96
    elif explicit_hangup and reliable_party != "UNKNOWN":
        reason = f"{reliable_party}_HANGUP"
        party = reliable_party
        detected = True
        confidence = 0.95
    elif primary_values or party_values:
        confidence = 0.45
        if len(roles) > 1:
            evidence.append("Conflicting disconnecting-party metadata.")
        elif party_values and not explicit_hangup:
            evidence.append("Disconnecting-party labels alone do not establish a premature hangup.")
    else:
        # Consider only the tail, not greetings or a resolved earlier objection.
        tail: str = (transcript or "").strip()[-600:]
        closing: re.Match[str] | None = re.search(
            r"\b(?:goodbye|have a (?:good|great) day|thank you for your time|take care)\b",
            tail, re.I,
        )
        if closing and not incomplete:
            reason = "COMPLETED"
            confidence = 0.55
            evidence.append("Transcript tail contains a possible normal closing; telephony completion is unverified.")

    if incomplete:
        evidence.append("Recording/transcript is marked incomplete; this does not establish a telephony disconnect.")

    return {
        "call_end_reason": reason,
        "hangup_detected": detected,
        "hangup_party": party,
        "hangup_confidence": confidence,
        "hangup_evidence": evidence,
        "last_completed_script_step": None,
        "call_duration_seconds": duration,
        # An agent disconnect does not by itself establish improper termination.
        "agent_termination_flag": None,
    }
