"""Single authoritative final grading decision."""
from __future__ import annotations


PASS = "PASS"
FAIL = "FAIL"
HANGUP = "HANGUP"
NON_GRADABLE = "NON_GRADABLE"
REVIEW_REQUIRED = "REVIEW_REQUIRED"


def _status(value) -> str:
    return str(value or "").strip().casefold().replace("-", "_").replace(" ", "_")


def determine_final_result(score, status=None, critical_fail: bool = False) -> str:
    """Return the canonical result used by storage, APIs, reports, and UI."""
    normalized = _status(status)
    if normalized in {"hangup", "customer_hangup", "hangup_during_transfer"}:
        return HANGUP
    if normalized in {"non_gradable", "not_gradable", "not_applicable"}:
        return NON_GRADABLE
    if normalized in {"review", "review_required", "grading_error", "technical_failure"}:
        return REVIEW_REQUIRED
    if critical_fail:
        return FAIL
    if normalized in {"partial", "partial_pass"}:
        return PASS
    try:
        numeric_score = float(score)
    except (TypeError, ValueError, OverflowError):
        return REVIEW_REQUIRED
    if numeric_score != numeric_score or numeric_score in {float("inf"), float("-inf")}:
        return REVIEW_REQUIRED
    return PASS if numeric_score > 50 else FAIL


def pass_rate_credit(result: str) -> bool | None:
    if result == PASS:
        return True
    if result == FAIL:
        return False
    return None
