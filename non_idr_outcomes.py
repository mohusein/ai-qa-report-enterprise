"""Top-level gradability outcomes for confirmed non-IDR shadow calls."""
from __future__ import annotations

import re

from config import MINIMUM_GRADABLE_SCRIPT_STEPS


QA_OUTCOMES = {"PASS", "FAIL", "NOT_GRADABLE", "NEEDS_REVIEW"}
NON_GRADABLE_REASONS = {
    "CUSTOMER_HANGUP", "EARLY_TERMINATION", "TECHNICAL_DISCONNECTION",
    "NO_CUSTOMER_CONNECTION", "VOICEMAIL_OR_ANSWERING_MACHINE", "WRONG_NUMBER",
    "LANGUAGE_BARRIER", "UNUSABLE_AUDIO", "INSUFFICIENT_CONVERSATION",
    "DUPLICATE_RECORDING", "TWO_AGENT_CONVERSATION", "UNKNOWN_TERMINATION",
}


def _truthy(value) -> bool:
    return str(value or "").strip().casefold() in {"1", "true", "yes", "y"}


def _meaningful_words(transcript: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", re.sub(r"\[[^]]+\]", " ", transcript or ""))


def _live_customer_evidence(transcript: str, metadata: dict) -> tuple[bool, bool]:
    answered = str(metadata.get("answered_status") or "").casefold()
    if re.search(r"no.?answer|busy|failed|unanswered|not.?connected", answered):
        return False, True
    if re.search(r"answered|connected|live", answered):
        return True, True
    speakers = set(re.findall(r"^(Speaker \d+|Agent|Customer|Client):", transcript or "", re.M | re.I))
    live = len({speaker.casefold() for speaker in speakers}) >= 2 or bool(
        re.search(r"\b(?:yes|no|that's right|correct|not interested|wrong number)\b", transcript or "", re.I)
    )
    return live, False


def determine_non_idr_outcome(program: str, transcript: str, metadata: dict,
                              call_end: dict, scoring: dict | None) -> dict:
    """Determine whether a non-IDR call had enough conversation for a fair grade."""
    metadata = metadata or {}
    scoring = scoring or {"criteria": [], "score": None}
    criteria = scoring.get("criteria") or []
    completed = [
        item for item in criteria
        if item.get("status") == "pass" and item.get("evidence_verified")
    ]
    steps = len(completed)
    last_step = completed[-1].get("key") if completed else None
    minimum = MINIMUM_GRADABLE_SCRIPT_STEPS.get(program, 3)
    words = _meaningful_words(transcript)
    live_customer, answered_is_reliable = _live_customer_evidence(transcript, metadata)
    lower = (transcript or "").casefold()
    reason = None
    confidence = float(call_end.get("hangup_confidence") or 0)
    evidence = list(call_end.get("hangup_evidence") or [])
    opening_opportunity = live_customer

    voicemail = _truthy(metadata.get("voicemail_detected")) or bool(re.search(
        r"leave (?:a|your) message|after the (?:tone|beep)|mailbox is full|"
        r"you have reached.*voicemail|answering machine", lower, re.I
    ))
    wrong_number = bool(re.search(
        r"wrong number|you have the wrong|doesn'?t live here|no one by that name", lower, re.I
    ))
    language_barrier = bool(re.search(
        r"don'?t speak english|no english|habla español|spanish speaker|language barrier", lower, re.I
    ))
    unusable = (
        len(words) < 2
        or bool(re.fullmatch(r"\s*(?:\[(?:silence|inaudible|unintelligible|no audio)[^]]*\]\s*)+", transcript or "", re.I))
        or metadata.get("audio_usable") is False
    )
    no_connection = (
        answered_is_reliable and not live_customer
    )
    duplicate = metadata.get("duplicate_recording") is True
    technical = call_end.get("call_end_reason") == "DISCONNECTED"

    if metadata.get("two_agent_conversation") is True:
        reason, confidence = "TWO_AGENT_CONVERSATION", 0.99
        evidence.append("intake metadata identifies a transferred two-agent conversation")
    elif duplicate:
        reason, confidence = "DUPLICATE_RECORDING", 0.99
        evidence.append("recording metadata marks this item as a duplicate")
    elif voicemail:
        reason, confidence, opening_opportunity = "VOICEMAIL_OR_ANSWERING_MACHINE", 0.95, False
        evidence.append("voicemail or answering-machine evidence detected")
    elif wrong_number:
        reason, confidence = "WRONG_NUMBER", 0.9
        evidence.append("customer states that the number is wrong")
    elif language_barrier:
        reason, confidence = "LANGUAGE_BARRIER", 0.85
        evidence.append("conversation identifies a language barrier")
    elif no_connection:
        reason, confidence, opening_opportunity = "NO_CUSTOMER_CONNECTION", 0.95, False
        evidence.append("telephony answered status shows no live connection")
    elif unusable:
        reason, confidence, opening_opportunity = "UNUSABLE_AUDIO", 0.9, False
        evidence.append("audio/transcript contains insufficient usable speech")
    elif technical:
        reason = "TECHNICAL_DISCONNECTION"
        confidence = max(confidence, 0.8)

    reached_minimum = steps >= minimum
    completed_call = call_end.get("call_end_reason") == "COMPLETED"
    confirmed_customer_hangup = call_end.get("call_end_reason") == "CUSTOMER_HANGUP" and confidence >= 0.8
    meaningful_engagement = live_customer and len(words) >= 12

    if reason:
        outcome = "NOT_GRADABLE"
    elif program not in MINIMUM_GRADABLE_SCRIPT_STEPS:
        outcome, reason = "NEEDS_REVIEW", "UNKNOWN_TERMINATION"
    elif confirmed_customer_hangup:
        outcome, reason = "NOT_GRADABLE", "CUSTOMER_HANGUP"
    elif reached_minimum:
        outcome = "PASS" if int(scoring.get("score") or 0) >= 80 else "FAIL"
    elif completed_call and meaningful_engagement:
        # A completed, substantive conversation gave the agent a reasonable
        # opportunity even when few script requirements were satisfied.
        outcome = "FAIL"
    elif completed_call:
        outcome, reason = "NOT_GRADABLE", "INSUFFICIENT_CONVERSATION"
    elif call_end.get("call_end_reason") == "AGENT_HANGUP":
        outcome, reason = "NOT_GRADABLE", "EARLY_TERMINATION"
    elif call_end.get("call_end_reason") == "POSSIBLE_HANGUP" and live_customer:
        outcome, reason = "NOT_GRADABLE", "EARLY_TERMINATION"
    elif live_customer and steps > 0:
        outcome, reason = "NOT_GRADABLE", "EARLY_TERMINATION"
    else:
        outcome, reason = "NEEDS_REVIEW", "UNKNOWN_TERMINATION"

    gradable = outcome in {"PASS", "FAIL"}
    termination_stage = (
        last_step or ("INTRODUCTION" if opening_opportunity else "PRE_CONNECTION")
    )
    return {
        "qa_outcome": outcome,
        "non_gradable_reason": reason,
        "gradable": gradable,
        "termination_stage": termination_stage,
        "last_completed_script_step": last_step,
        "hangup_detected": bool(call_end.get("hangup_detected")),
        "hangup_party": call_end.get("hangup_party") or "UNKNOWN",
        "termination_confidence": confidence,
        "termination_evidence": evidence,
        "duration_seconds": call_end.get("call_duration_seconds"),
        "excluded_from_agent_score": not gradable,
        "manual_review_required": outcome == "NEEDS_REVIEW",
        "minimum_gradable_steps": minimum,
        "completed_script_steps": steps,
        "opening_opportunity": opening_opportunity,
    }


def apply_outcome_reachability(scoring: dict | None, outcome: dict) -> dict | None:
    if scoring is None:
        return None
    updated = dict(scoring)
    criteria = [dict(item) for item in scoring.get("criteria") or []]
    if outcome["qa_outcome"] in {"NOT_GRADABLE", "NEEDS_REVIEW"}:
        last_key = outcome.get("last_completed_script_step")
        last_index = next(
            (index for index, item in enumerate(criteria) if item.get("key") == last_key),
            -1,
        )
        preserve_through = max(last_index, 0) if outcome.get("opening_opportunity") else last_index
        for index, item in enumerate(criteria):
            if index > preserve_through and item.get("status") == "fail":
                item["status"] = "NOT_REACHED"
                item["rationale"] = "The call ended before this script step was fairly reachable."
        updated.update({
            "criteria": criteria, "score": None,
            "points_earned": None, "points_available": None,
        })
    return updated


def non_idr_agent_outcome_metrics(rows: list[dict]) -> dict:
    gradable = [row for row in rows if bool(row.get("gradable"))]
    passed = sum(row.get("qa_outcome") == "PASS" for row in gradable)
    return {
        "gradable_calls": len(gradable), "passed_calls": passed,
        "pass_rate": round(passed / len(gradable) * 100, 1) if gradable else None,
        "excluded_calls": sum(not bool(row.get("gradable")) for row in rows),
    }
