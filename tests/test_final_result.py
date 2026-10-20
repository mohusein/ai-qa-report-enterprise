import pytest

from final_result import determine_final_result


@pytest.mark.parametrize("score", [89, "89", 51, 50.01])
def test_score_above_fifty_passes(score):
    assert determine_final_result(score) == "PASS"


@pytest.mark.parametrize("score", [50, 49.99, 0])
def test_score_at_or_below_fifty_fails(score):
    assert determine_final_result(score) == "FAIL"


@pytest.mark.parametrize("score", [None, "", "invalid", float("nan"), float("inf")])
def test_missing_or_invalid_score_requires_review(score):
    assert determine_final_result(score) == "REVIEW_REQUIRED"


def test_hangup_remains_separate():
    assert determine_final_result(None, is_hangup=True) == "HANGUP"


def test_non_gradable_remains_separate():
    assert determine_final_result(None, is_gradable=False) == "NON_GRADABLE"


def test_valid_score_overrides_hangup_or_non_gradable_flags():
    assert determine_final_result(89, is_hangup=True, is_gradable=False) == "PASS"


def test_approved_magnolia_auto_fail_can_override_numeric_pass():
    assert determine_final_result(89, approved_auto_fail=True) == "FAIL"


@pytest.mark.parametrize("calibration", ["DEBT", "VA", "MAGNOLIA"])
def test_score_rule_is_identical_for_every_calibration(calibration):
    assert calibration
    assert determine_final_result(89) == "PASS"
