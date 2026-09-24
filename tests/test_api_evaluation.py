import json

import api.main as api


def test_evaluation_filters_legacy_empathy_without_crashing(monkeypatch):
    grading = {"criteria": [
        {"key": "empathy", "status": "pass"},
        {"key": "program_overview", "status": "pass"},
    ]}

    def rows(sql, params=()):
        if "FROM CallEvaluations e" in sql:
            return [{
                "evaluation_id": 103, "call_group_id": None,
                "grading_json": json.dumps(grading),
            }]
        return []

    monkeypatch.setattr(api, "fetch_rows", rows)
    result = api.evaluation(103)
    visible = json.loads(result["grading_json"])
    assert [item["key"] for item in visible["criteria"]] == ["program_overview"]
