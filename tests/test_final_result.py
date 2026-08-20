import pytest

from final_result import determine_final_result


@pytest.mark.parametrize("score", [51, 50.01])
def test_score_above_fifty_passes(score):
    assert determine_final_result(score) == "PASS"


@pytest.mark.parametrize("score", [50, 49.99])
def test_score_at_or_below_fifty_fails(score):
    assert determine_final_result(score) == "FAIL"


def test_partial_is_pass():
    assert determine_final_result(10, " partial ") == "PASS"


@pytest.mark.parametrize("score", [None, "", "invalid", float("nan"), float("inf")])
def test_missing_or_invalid_score_requires_review(score):
    assert determine_final_result(score) == "REVIEW_REQUIRED"


def test_hangup_remains_separate():
    assert determine_final_result(100, "hangup") == "HANGUP"


def test_non_gradable_remains_separate():
    assert determine_final_result(100, "non_gradable") == "NON_GRADABLE"


def test_critical_failure_overrides_high_score():
    assert determine_final_result(99, critical_fail=True) == "FAIL"


def test_stale_review_label_does_not_override_valid_score():
    assert determine_final_result(51, "review_required") == "PASS"
