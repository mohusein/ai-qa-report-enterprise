import json

import pytest

from scripts.replay_agent_question_credit import replay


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
    assert result["branch_answers_unchanged"] == {"current_enrollment": "unknown"}


def test_replay_does_not_infer_a_multi_recording_timeline():
    source = evaluation()
    source["recordings"] *= 2
    with pytest.raises(ValueError, match="one recording"):
        replay(source, None, None)
