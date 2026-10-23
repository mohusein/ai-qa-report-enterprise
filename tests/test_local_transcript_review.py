import copy
import json
from types import SimpleNamespace

import pytest

from calibration_profiles import PROFILES
import program_calibration as calibration
from criterion_credit import finalize_question_credit
from scripts.replay_local_transcript_review import reviewed_decisions
from test_program_calibrations import response_for, metadata


def test_prompt_supplies_every_actual_criterion_weight():
    profile = PROFILES["DEBT"]
    prompt = calibration._prompt(profile, "complete conversation", metadata("DEBT"), "COMPLETE_CALL")
    for criterion in profile.criteria:
        assert f"- {criterion.criterion_id} [{criterion.severity}]\n  Points weight: {criterion.points}\n" in prompt


def test_invalid_credit_keeps_original_submission_for_review():
    item = {"status": "pass", "points": 3, "points_earned": 5}
    result = finalize_question_credit(item)
    assert result["status"] == "review_required"
    assert result["points_earned"] is None
    assert result["credit_validation"] == {"original_status": "pass", "submitted_points_earned": 5,
                                            "points_available": 3, "code": "invalid_earned_points"}


@pytest.mark.parametrize("repair_points,expected", [(3, "PASS"), (5, "REVIEW_REQUIRED")])
def test_credit_conflicts_request_targeted_repair_without_clamping(monkeypatch, repair_points, expected):
    first = json.loads(response_for(PROFILES["DEBT"]).choices[0].message.content)
    target = next(x for x in first["criteria"] if x["criterion_id"] == "DEBT_PAYMENT_STATUS")
    target["points_earned"] = 5
    second = {"criteria": [{**target, "points_earned": repair_points}], "branch_answers": first["branch_answers"]}
    replies = iter([first, second])
    requests = []
    def create(**kwargs):
        requests.append(copy.deepcopy(kwargs))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(next(replies))))])
    monkeypatch.setattr(calibration, "get_openai_client", lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setattr(calibration, "detect_call_end", lambda *_: {})
    context = metadata("DEBT")
    grade = calibration.grade_program_call(context["timestamp_segments"][0]["text"], context, forced_program="DEBT")
    assert len(requests) == 2 and grade["overall_status"] == expected
    assert "DEBT_PAYMENT_STATUS:invalid_earned_points" in requests[1]["messages"][-1]["content"]
    assert "Points weight is 3" in requests[1]["messages"][-1]["content"]
    item = next(x for x in grade["criteria"] if x["criterion_id"] == "DEBT_PAYMENT_STATUS")
    assert item["points_earned"] == (3 if repair_points == 3 else None)
    assert item['model_reassessment_history'][0]['points_earned'] == 5
    assert item['model_credit']['points_earned'] == repair_points


@pytest.mark.parametrize("program", list(PROFILES))
def test_offline_scorer_uses_same_gates_without_model_or_input_mutation(monkeypatch, program):
    monkeypatch.setattr(calibration, "get_openai_client", lambda: pytest.fail("Unexpected model request"))
    context = metadata(program)
    raw = json.loads(response_for(PROFILES[program]).choices[0].message.content)
    original = copy.deepcopy((context, raw))
    grade = calibration.score_program_decisions(context["timestamp_segments"][0]["text"], context, raw, program=program)
    assert grade["score"] == 100 and grade["overall_status"] == "PASS"
    assert (context, raw) == original


def test_offline_scorer_cannot_clear_fabricated_evidence_or_incomplete_sources():
    raw = json.loads(response_for(PROFILES["VA"]).choices[0].message.content)
    raw["criteria"][0]["evidence"] = "Invented words that were never spoken"
    context = metadata("VA")
    assert calibration.score_program_decisions("complete", context, raw, program="VA")["overall_status"] == "REVIEW_REQUIRED"
    context["transcript_complete"] = False
    with pytest.raises(ValueError, match="complete"):
        calibration.score_program_decisions("complete", context, raw, program="VA")


def source_fixture():
    context = metadata("DEBT")
    for turn in context['timestamp_segments']:
        turn.update(ingestion_id=1, recording_id='local-source')
    raw = json.loads(response_for(PROFILES["DEBT"]).choices[0].message.content)
    grade = calibration.score_program_decisions(context["timestamp_segments"][0]["text"], context, raw, program="DEBT")
    grade.update(audio_validation_status="valid")
    target = next(x for x in grade["criteria"] if x["criterion_id"] == "DEBT_PAYMENT_STATUS")
    target.update(status="review_required", points_earned=None)
    snapshot = {"evaluation": {"evaluation_id": 1, "call_group_id": "local-fixture", "grading_json": grade},
                "recordings": [{"call_group_id": "local-fixture", "ingestion_id": 1, "record_id": "local-source",
                                "transcription_status": "completed", "transcription_segments_json": context["timestamp_segments"]}],
                "reviews": []}
    review = {"evaluation_id": 1, "reviewer": "local_transcript_review", "decisions": [{
        "criterion_id": "DEBT_PAYMENT_STATUS", "expected_status": "review_required", "status": "pass",
        "points_earned": 3, "rubric_rule": target["rule"], "source_segment_indexes": [0],
        "rationale": "Fixture adjudication for source and history controls."}]}
    return snapshot, review


def test_local_adjudication_cites_exact_turns_and_preserves_source_roles():
    snapshot, review = source_fixture()
    original = copy.deepcopy(snapshot)
    _, raw, context = reviewed_decisions(snapshot, review, PROFILES["DEBT"])
    assert snapshot == original
    assert "speaker_role_reviewed" not in context["timestamp_segments"][0]
    target = next(x for x in raw["criteria"] if x["criterion_id"] == "DEBT_PAYMENT_STATUS")
    assert target["evidence"][0]["excerpt"] == context["timestamp_segments"][0]["text"]


@pytest.mark.parametrize("change", ["human_review", "different_call", "changed_rule", "wrong_index", "duplicate", "resolved", "incomplete"])
def test_local_review_rejects_stale_or_invalid_authority_and_sources(change):
    snapshot, review = source_fixture()
    decision = review["decisions"][0]
    if change == "human_review":
        snapshot["reviews"] = [{"evaluation_id": 1}]
    elif change == "different_call":
        review["evaluation_id"] = 2
    elif change == "changed_rule":
        decision["rubric_rule"] = "Different rule"
    elif change == "wrong_index":
        decision["source_segment_indexes"] = [True]
    elif change == "duplicate":
        review["decisions"].append(copy.deepcopy(decision))
    elif change == "resolved":
        next(x for x in snapshot["evaluation"]["grading_json"]["criteria"] if x["criterion_id"] == decision["criterion_id"])["status"] = "pass"
    else:
        snapshot["evaluation"]["grading_json"]["audio_validation_status"] = "invalid"
    with pytest.raises(ValueError):
        reviewed_decisions(snapshot, review, PROFILES["DEBT"])


def test_local_replay_preserves_exact_unicode_history_and_never_requests_a_model(tmp_path, monkeypatch):
    import hashlib
    import sqlite3
    import sys
    from scripts import replay_local_transcript_review as replay
    snapshot, review = source_fixture()
    snapshot["evaluation"]["transcription_text"] = snapshot["recordings"][0]["transcription_segments_json"][0]["text"]
    snapshot["evaluation"]["qa_summary"] = "Original résumé — source unchanged."
    source = tmp_path / "source.json"
    source.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    original_bytes = source.read_bytes()
    review["source_sha256"] = hashlib.sha256(original_bytes).hexdigest()
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review), encoding="utf-8")
    output = tmp_path / "result"
    monkeypatch.setattr(sys, "argv", ["replay", "--source", str(source), "--review", str(review_path), "--output", str(output)])
    monkeypatch.setattr(calibration, "get_openai_client", lambda: pytest.fail("Unexpected model request"))
    replay.main()
    assert source.read_bytes() == original_bytes
    with sqlite3.connect(output / "call-review.private.sqlite") as conn:
        assert json.loads(conn.execute("SELECT snapshot_json FROM GradeHistory").fetchone()[0]) == snapshot["evaluation"]
        after = json.loads(conn.execute("SELECT snapshot_json FROM Evaluation").fetchone()[0])
        assert after["overall_status"] == "PASS" and after["qa_score"] == 100
        assert after["model_name"] == "local-transcript-review"
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert summary["remote_writes"] is False and summary["model_requests"] == 0
