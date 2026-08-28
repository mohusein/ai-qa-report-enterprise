import json

import api.main as api


def test_api_returns_saved_result_without_recalculating():
    row = {"qa_score": 89, "overall_status": "PASS", "grading_json": json.dumps({
        "critical_failures": [{"criterion_id": "ignored-for-final-result"}],
    })}
    result = api._canonicalize_result(row)
    assert result["overall_status"] == "PASS"
    assert result["final_result"] == "PASS"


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


def test_evaluation_exposes_calibration_routing_audit(monkeypatch):
    def rows(sql, params=()):
        if "FROM CallEvaluations e" in sql:
            return [{
                "evaluation_id": 104,
                "call_group_id": "group-104",
                "grading_json": "{}",
                "source_dialer": "vicidial_green",
                "campaign_id": "MOR",
                "list_id": "202608071",
                "selected_calibration": "MAGNOLIA",
                "calibration_program": "MAGNOLIA",
                "calibration_selection_method": "DIALER_CAMPAIGN",
                "calibration_selection_reason": "Exact verified route",
                "raw_disposition": "XFER",
                "canonical_disposition": "TRANSFERRED",
                "disposition_description": "Successful Transfer",
                "disposition_resolution_status": "RESOLVED",
                "disposition_source_table": "vicidial_closer_log",
                "disposition_source_call_id": "redacted",
                "calibration_routing_error": None,
                "recording_id": "rec-104",
                "disposition": "XFER",
                "transcript_status": "completed",
                "transcript_length": 4567,
                "grading_status": "PASS",
                "qa_score": 100,
                "review_reason": None,
                "processing_error": None,
                "is_gradable": True,
                "non_gradable_reason_code": None,
                "non_gradable_reason_detail": None,
                "audio_format": "mp3",
                "audio_duration_seconds": 187,
                "audio_validation_status": "valid",
                "transcript_word_count": 420,
            }]
        if "SELECT r.ingestion_id" in sql:
            return []
        if "SELECT metadata_json" in sql:
            return [{"metadata_json": json.dumps({
                "source_dialer": "vicidial_green", "campaign_id": "MOR",
                "list_id": "202608071",
            })}]
        return []

    monkeypatch.setattr(api, "fetch_rows", rows)
    result = api.evaluation(104)
    assert result["source_dialer"] == "vicidial_green"
    assert result["selected_calibration"] == "MAGNOLIA"
    assert result["calibration_selection_method"] == "DIALER_CAMPAIGN"
    assert result["calibration_selection_reason"] == "Exact verified route"
    assert result["raw_disposition"] == "XFER"
    assert result["canonical_disposition"] == "TRANSFERRED"
    assert result["disposition_resolution_status"] == "RESOLVED"
    assert result["recording_id"] == "rec-104"
    assert result["transcript_status"] == "completed"
    assert result["grading_status"] == "PASS"
    assert result["audio_format"] == "mp3"
    assert result["transcript_word_count"] == 420
def test_segments_endpoint_maps_legacy_fields_and_drops_empty_rows(monkeypatch):
    import api.main as api
    import json
    monkeypatch.setattr(api, "fetch_rows", lambda *args, **kwargs: [{
        "ingestion_id": 7, "filename": "green.mp3", "segment_number": 1,
        "segment_order": 1, "transcription_segments_json": json.dumps([
            {"speaker": "UNKNOWN", "text": "Hello, this is Jane Smith.", "start": 46, "end": 50},
            {"speaker": "UNKNOWN", "text": "", "start": 50, "end": 51},
        ]),
    }])
    result = api.evaluation_segments(99)
    assert result["items"] == [{
        "speaker_id": "SPEAKER_00", "speaker_role": "agent", "speaker_label": "Agent",
        "text": "Hello, this is Jane Smith.", "start_seconds": 46.0,
        "end_seconds": 50.0, "confidence": None, "words": [],
        "ingestion_id": 7, "filename": "green.mp3",
    }]
