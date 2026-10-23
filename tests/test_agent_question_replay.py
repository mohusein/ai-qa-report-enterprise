import json

import pytest

from scripts.replay_agent_question_credit import replay as replay_snapshot


def replay(evaluation, find_question, apply_credit, **changes):
    defaults = dict(validate_branches=lambda answers, segments, duration: answers or {},
                    question_exclusions=lambda answers: {"question": answers.get("current_enrollment", {}).get("value") == "yes"})
    defaults.update(changes)
    return replay_snapshot(evaluation, find_question, apply_credit, **defaults)


def evaluation():
    return dict(evaluation_id=7609, grading={
        "branch_answers": {"current_enrollment": {"value": "unknown"}},
        "criteria": [
            dict(criterion_id="question", status="review_required", points=5, points_earned=None),
            dict(criterion_id="eligibility", status="review_required", points=10, points_earned=None),
            dict(criterion_id="excluded", status="not_applicable", points=5, points_earned=None),
        ],
    }, recordings=[dict(ingestion_id=1, record_id="synthetic", metadata_json="{}",
                        transcription_segments_json=json.dumps([dict(text="Synthetic question?", speaker_role="agent")]))])


def test_local_replay_adds_question_points_without_resolving_eligibility():
    def find(key, segments, duration):
        assert segments[0]["recording_id"] == "synthetic"
        return {"status": "pass"} if key == "question" else None

    result = replay(evaluation(), find, lambda item, found: {**item, **found})
    assert result["before"]["earned_points"] == 0
    assert result["after"]["earned_points"] == 5
    assert result["after"]["possible_points"] == 15
    assert result["after"]["pending_points"] == 10
    assert result["after"]["numeric_score"] is None
    assert result["after"]["pending_criteria"] == ["eligibility"]
    assert result["verified_branch_answers"] == {"current_enrollment": "unknown"}


def test_replay_does_not_infer_a_multi_recording_timeline():
    source = evaluation()
    source["recordings"] *= 2
    with pytest.raises(ValueError, match="one recording"):
        replay(source, None, None)


def test_saved_not_applicable_is_not_a_verified_exclusion():
    source = evaluation()
    source["grading"]["criteria"][0].update(status="not_applicable")
    result = replay(source, lambda key, *args: {"status": "pass"} if key == "question" else None,
                    lambda item, proof: {**item, **proof})
    assert result["after"]["earned_points"] == 5
    assert result["changes"][0]["before"] == "not_applicable"


def test_current_verified_exclusion_still_overrides_question_credit():
    source = evaluation()
    result = replay(source, lambda key, *args: {"status": "pass"} if key == "question" else None,
                    lambda item, proof: {**item, **proof},
                    validate_branches=lambda *args: {"current_enrollment": {"value": "yes"}})
    assert result["after"]["earned_points"] == 0
    assert result["after"]["possible_points"] == 10


@pytest.mark.parametrize("key,wrong", [("ingestion_id", 999), ("recording_id", "other-recording")])
def test_replay_rejects_conflicting_segment_provenance(key, wrong):
    source = evaluation()
    source["recordings"][0]["transcription_segments_json"] = json.dumps([
        dict(text="How much do you owe on those?", speaker_role="agent", **{key: wrong}),
    ])
    with pytest.raises(ValueError, match="conflicts with enclosing recording"):
        replay(source, None, None)


def test_unverified_saved_exclusion_without_question_returns_to_review():
    source = evaluation()
    source["grading"]["criteria"][0]["status"] = "not_applicable"
    result = replay(source, lambda *args: None, None)
    assert "question" in result["after"]["pending_criteria"]
    assert result["after"]["possible_points"] == 15
