"""Single authoritative final grading decision."""
from __future__ import annotations


PASS = "PASS"
FAIL = "FAIL"
HANGUP = "HANGUP"
NON_GRADABLE = "NON_GRADABLE"
REVIEW_REQUIRED = "REVIEW_REQUIRED"


def numeric_score(score) -> float | None:
    """Normalize finite numeric and numeric-string scores."""
    try:
        value = float(score)
    except (TypeError, ValueError, OverflowError):
        return None
    if value != value or value in {float("inf"), float("-inf")}:
        return None
    return value


def determine_final_result(score, is_hangup: bool = False, is_gradable: bool = True) -> str:
    """Return the universal result; every valid score outranks every label."""
    value = numeric_score(score)
    if value is not None:
        return PASS if value > 50 else FAIL
    if is_hangup:
        return HANGUP
    if not is_gradable:
        return NON_GRADABLE
    return REVIEW_REQUIRED


def pass_rate_credit(result: str) -> bool | None:
    if result == PASS:
        return True
    if result == FAIL:
        return False
    return None
