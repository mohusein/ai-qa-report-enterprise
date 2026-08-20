from rubric import CRITERIA, score_criteria


def test_evidence_verification_ignores_labels_timestamps_and_punctuation():
    from rubric import evidence_is_verifiable
    transcript = "[00:01:12] Speaker AGENT: Yes, I can bring the specialist on the line."
    assert evidence_is_verifiable(
        'Agent: "Yes I can bring the specialist on the line"', transcript
    )


def _results(status="pass", evidence="Agent: verified evidence phrase"):
    return [
        {"key": criterion.key, "status": status, "evidence": evidence, "rationale": "test"}
        for criterion in CRITERIA
    ]


def test_all_verified_passes_score_100():
    result = score_criteria(_results(), "Agent: verified evidence phrase")
    assert result["score"] == 100
    assert result["critical_failure"] is False


def test_unverifiable_evidence_cannot_earn_points():
    result = score_criteria(_results(evidence="invented quote"), "Different transcript")
    assert result["score"] == 0


def test_partial_is_normalized_to_full_pass():
    result = score_criteria(
        _results(status="partial"), "Agent: verified evidence phrase"
    )
    assert result["score"] == 100
    assert {item["status"] for item in result["criteria"]} == {"pass"}


def test_critical_failure_does_not_override_equal_weight_score():
    results = _results()
    results[1]["status"] = "fail"
    results[1]["evidence"] = ""
    result = score_criteria(results, "Agent: verified evidence phrase")
    assert result["score"] == 97
    assert result["critical_failure"] is True


def test_calibration_contains_all_workbook_sections_and_criteria():
    assert len(CRITERIA) == 31
    assert {item.section for item in CRITERIA} == {
        "Connect", "Learn", "Options", "Sell", "Expectations"
    }
    result = score_criteria(_results(), "Agent: verified evidence phrase")
    assert result["points_available"] == sum(item.points for item in CRITERIA)
    assert {item["points_available"] for item in result["criteria"]} == {
        item.points for item in CRITERIA
    }
