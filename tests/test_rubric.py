from rubric import CRITERIA, score_criteria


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
    assert result["score"] is None
    assert result["review_required"] is True
    assert result["points_earned"] == 0


def test_partial_retains_half_of_weighted_points():
    result = score_criteria(
        _results(status="partial"), "Agent: verified evidence phrase"
    )
    assert result["score"] == 50
    assert {item["status"] for item in result["criteria"]} == {"partial"}


def test_evidence_backed_critical_failure_uses_weighted_score():
    results = _results()
    results[1]["status"] = "fail"
    results[1]["evidence"] = "Agent: verified evidence phrase"
    result = score_criteria(results, "Agent: verified evidence phrase")
    assert result["score"] == round((sum(c.points for c in CRITERIA) - CRITERIA[1].points) / sum(c.points for c in CRITERIA) * 100, 2)
    assert result["critical_failure"] is True


def test_calibration_contains_all_workbook_sections_and_criteria():
    assert len(CRITERIA) == 31
    assert {item.section for item in CRITERIA} == {
        "Connect", "Learn", "Options", "Sell", "Expectations"
    }
    result = score_criteria(_results(), "Agent: verified evidence phrase")
    assert result["points_available"] == sum(c.points for c in CRITERIA) == 100
    assert [item["points_available"] for item in result["criteria"]] == [c.points for c in CRITERIA]
