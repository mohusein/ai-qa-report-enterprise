import importlib.util
from pathlib import Path
import copy


spec = importlib.util.spec_from_file_location(
    "local_timestamp_regrade", Path(__file__).parents[1] / "scripts/regrade_optional_timestamps_local.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def pending(**changes):
    return {"criterion_id": "income", "status": "review_required", "points": 7,
            "original_evidence": "I have a steady income.",
            "evidence_validation": {"code": "excerpt_mismatch", "original_status": "pass"},
            **changes}


def test_prior_pass_requires_preserved_decision_and_evidence():
    assert runner.prior_decision(pending())["status"] == "pass"
    assert runner.prior_decision(pending(original_evidence=None)) is None
    assert runner.prior_decision(pending(evidence_validation={"original_status": "review_required"},
                                        evidence_validation_reason="Timestamp failed")) is None


def test_semantic_and_branch_failures_cannot_be_promoted():
    assert runner.prior_decision(pending(semantic_validation={"supported": False})) is None
    assert runner.prior_decision(pending(branch_blockers={"enrollment": {}})) is None
    assert runner.prior_decision(pending(rule_validation={"status": "unresolved"})) is None


def test_preserved_partial_points_are_not_inflated_to_full_weight():
    candidate = runner.prior_decision(pending(points_earned=3.5))
    assert candidate["points_earned"] == 3.5


def test_recovered_income_earns_seven_points_and_pass_without_changing_original():
    from criterion_credit import finalize_question_credit
    from final_result import determine_final_result, pass_rate_credit
    grade = {"criteria": [pending()], "review_flags": [pending()], "score": None}
    before = copy.deepcopy(grade)
    def validate(item, *_args, **_kwargs):
        return {**item, "evidence_verified": True, "timestamp_verified": False}, None
    after, changes = runner.regrade(grade, [], "I have a steady income.", None,
                                   validate, finalize_question_credit,
                                   determine_final_result, pass_rate_credit)
    assert after["score"] == 100 and after["overall_status"] == "PASS"
    assert after["criteria"][0]["points_earned"] == 7
    assert changes[0]["points_after"] == 7
    assert grade == before


def test_other_review_blockers_keep_overall_review_and_preserve_earned_points():
    from criterion_credit import finalize_question_credit
    from final_result import determine_final_result, pass_rate_credit
    other = {"criterion_id": "identity", "status": "review_required", "points": 3}
    grade = {"criteria": [pending(), other], "review_flags": [pending(), other]}
    def validate(item, *_args, **_kwargs):
        return {**item, "evidence_verified": True}, None
    after, _ = runner.regrade(grade, [], "", None, validate, finalize_question_credit,
                             determine_final_result, pass_rate_credit)
    assert after["overall_status"] == "REVIEW_REQUIRED" and after["score"] is None
    assert after["points_earned"] == 7
    assert after["review_flags"] == [other]


def test_human_review_is_never_written_to_local_regrade_database(tmp_path, monkeypatch):
    import json
    import sqlite3
    import sys
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"evaluations": [{"evaluation_id": 1,
        "reviewed_by": "human", "grading_json": {"criteria": [pending()]}}],
        "recordings": [], "reviews": []}))
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["regrade", "--source", str(source),
        "--output", str(output), "--grader-root", str(Path(__file__).parents[1])])
    runner.main()
    with sqlite3.connect(output / "regraded-calls.private.sqlite") as conn:
        assert conn.execute("SELECT count(*) FROM Evaluations").fetchone()[0] == 0
        assert conn.execute("SELECT disposition FROM Audit").fetchone()[0] == "human_review_preserved"
