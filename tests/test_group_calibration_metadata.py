"""Routing regressions using non-personal metadata from recording 2020082."""
import json
from datetime import timedelta

import pytest

from calibration_routing import select_calibration
from test_call_grouping import (
    BASE, _database, _recording, assign_recording_to_group, store_segment_transcript,
)
from ingestion.call_grouping import combined_group_transcript


def test_recording_2020082_keeps_iconic_calibration_through_grouping(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    row, metadata = _recording(conn, 2020082)
    calibration = {
        "source_dialer": "vicidial_blue",
        "source_program": "InbSterling",
        "campaign_id": "InbSterling",
        "list_id": "202610166",
        "client_name": "Iconic Debt Relief",
        "primary_client_name": "Iconic Debt Relief",
        "source_id": "SOURCE011",
        "metadata_sync_complete": True,
        "filename_loan_hint": None,
        "loan_hint_reliable": False,
        "selected_calibration": "IDRDEBT",
        "calibration_key": "IDRDEBT",
        "calibration_selection_method": "VICIDIAL_METADATA",
        "calibration_selection_reason": "Authoritative client metadata",
        "script_resolution_status": "resolved",
        "resolved_client": "Iconic Debt Relief",
    }
    metadata.update(calibration)
    conn.execute("UPDATE IngestedRecordings SET metadata_json=? WHERE ingestion_id=?",
                 (json.dumps(metadata), row["ingestion_id"]))
    conn.commit()
    row = conn.execute("SELECT * FROM IngestedRecordings WHERE ingestion_id=?",
                       (row["ingestion_id"],)).fetchone()
    group_id, _ = assign_recording_to_group(conn, row, metadata)
    store_segment_transcript(conn, row["ingestion_id"], "Synthetic conversation.")

    transcript, _, grouped = combined_group_transcript(conn, group_id)
    route = select_calibration(grouped, transcript)
    assert route["selected_calibration"] == "IDRDEBT"
    assert route["calibration_selection_method"] == "VICIDIAL_METADATA"
    assert route["calibration_routing_error"] is None
    for key, value in calibration.items():
        if value is not None:
            assert grouped[key] == value
    conn.close()


@pytest.mark.parametrize("key", [
    "client", "client_name", "primary_client_name", "campaign_name",
    "src", "script_src", "script_type", "source_id", "vendor_lead_code",
])
def test_routing_evidence_on_later_segment_is_preserved(tmp_path, monkeypatch, key):
    conn = _database(tmp_path, monkeypatch)
    first, first_metadata = _recording(conn, 1, linkedid="calibration-call")
    second, second_metadata = _recording(
        conn, 2, linkedid="calibration-call", start=BASE + timedelta(minutes=2),
    )
    second_metadata.update({key: "IDRDEBT", "metadata_sync_complete": False})
    conn.execute("UPDATE IngestedRecordings SET metadata_json=? WHERE ingestion_id=?",
                 (json.dumps(second_metadata), second["ingestion_id"]))
    conn.commit()
    group_id, _ = assign_recording_to_group(conn, first, first_metadata)
    assert assign_recording_to_group(conn, second, second_metadata)[0] == group_id
    for row in (first, second):
        store_segment_transcript(conn, row["ingestion_id"], "Synthetic conversation.")
    _, _, grouped = combined_group_transcript(conn, group_id)
    assert grouped[key] == "IDRDEBT"
    assert grouped["metadata_sync_complete"] is False
    assert select_calibration(grouped)["selected_calibration"] == "IDRDEBT"
    conn.close()
