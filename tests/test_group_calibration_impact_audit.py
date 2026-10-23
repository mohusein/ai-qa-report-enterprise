import json

from scripts.audit_group_calibration_impact import MetadataRows, audit


class Snapshot:
    def __init__(self, saved_calibration=None):
        self.saved_calibration = saved_calibration

    def execute(self, sql, params=()):
        assert sql.lstrip().upper().startswith("SELECT")
        if "FROM CallEvaluations" in sql:
            return MetadataRows([{
                "evaluation_id": 7605, "call_group_id": "test-group",
                "selected_calibration": self.saved_calibration,
                "calibration_selection_method": "UNMAPPED",
                "overall_status": "REVIEW_REQUIRED",
            }])
        return MetadataRows([{
            "call_group_id": "test-group", "ingestion_id": 1,
            "record_id": "2020082", "segment_number": 1, "segment_order": 1,
            "call_started_at": None, "call_ended_at": None,
            "transcription_status": "completed",
            "metadata_json": json.dumps({
                "source_dialer": "vicidial_blue", "campaign_id": "InbSterling",
                "list_id": "202610166", "client_name": "Iconic Debt Relief",
            }),
        }])


def test_audit_counts_missing_calibration_without_loading_transcript_or_writing():
    result = audit(Snapshot())
    assert result["affected_count"] == 1
    assert result["other_affected_excluding_7605"] == 0
    assert result["by_target_calibration"] == {"IDRDEBT": 1}
    assert result["affected"][0]["group_route_before"] is None
    assert result["affected"][0]["group_route_after"] == "IDRDEBT"


def test_audit_does_not_count_a_saved_calibration_already_correct():
    result = audit(Snapshot(saved_calibration="IDRDEBT"))
    assert result["affected_count"] == 0
    assert result["routing_changes_with_saved_target_already_correct"] == 1


def test_replay_rejects_grouping_writes():
    import pytest
    with pytest.raises(RuntimeError, match="attempted a write"):
        MetadataRows([]).execute("UPDATE CallGroups SET updated_at='now'")
