from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import db
from ingestion.call_grouping import (
    assign_recording_to_group, combined_group_transcript, parse_timestamp,
    store_segment_transcript,
)


BASE = datetime(2026, 8, 3, 12, 0, tzinfo=timezone.utc)


def _database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "groups.db")
    db.init_db()
    return db.get_connection()


def _recording(conn, number, *, start=BASE, duration=60, phone="6025550100",
               agent="agent1", linkedid=None):
    metadata = {
        "record_id": str(number), "source_call_id": f"leg-{number}",
        "agent_username": agent, "lead_phone": phone,
        "call_started_at": start.isoformat() if start else None,
        "duration": duration, "linkedid": linkedid,
    }
    row = db.observe_remote_recording(
        conn, source="source-a", remote_path=f"/recording/{number}.mp3",
        filename=f"{number}.mp3", remote_size=100,
        remote_modified_at=number, metadata=metadata,
    )
    return row, metadata


def test_two_segments_with_same_shared_call_id(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, first_meta = _recording(conn, 1, linkedid="conversation-1")
    second, second_meta = _recording(
        conn, 2, start=BASE + timedelta(minutes=20), agent="agent2",
        linkedid="conversation-1",
    )
    assert assign_recording_to_group(conn, first, first_meta)[0] == \
        assign_recording_to_group(conn, second, second_meta)[0]
    assert conn.execute("SELECT COUNT(*) FROM CallGroupRecordings").fetchone()[0] == 2
    conn.close()


def test_same_caller_and_agent_within_five_minutes(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1, duration=60)
    second, meta2 = _recording(conn, 2, start=BASE + timedelta(minutes=5))
    assert assign_recording_to_group(conn, first, meta1)[0] == \
        assign_recording_to_group(conn, second, meta2)[0]
    conn.close()


def test_same_caller_but_different_agents_do_not_fallback_group(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1)
    second, meta2 = _recording(conn, 2, start=BASE + timedelta(minutes=2), agent="agent2")
    assert assign_recording_to_group(conn, first, meta1)[0] != \
        assign_recording_to_group(conn, second, meta2)[0]
    conn.close()


def test_same_caller_and_agent_on_separate_dates_do_not_group(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1)
    second, meta2 = _recording(conn, 2, start=BASE + timedelta(days=1))
    assert assign_recording_to_group(conn, first, meta1)[0] != \
        assign_recording_to_group(conn, second, meta2)[0]
    conn.close()


def test_same_caller_and_agent_outside_window_do_not_group(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1, duration=60)
    second, meta2 = _recording(conn, 2, start=BASE + timedelta(minutes=7))
    assert assign_recording_to_group(conn, first, meta1)[0] != \
        assign_recording_to_group(conn, second, meta2)[0]
    conn.close()


def test_transferred_agents_group_with_reliable_linkedid(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1, agent="sales", linkedid="transfer-1")
    second, meta2 = _recording(
        conn, 2, start=BASE + timedelta(hours=1), agent="closer", linkedid="transfer-1"
    )
    group_id = assign_recording_to_group(conn, first, meta1)[0]
    assert group_id == assign_recording_to_group(conn, second, meta2)[0]
    store_segment_transcript(conn, first["ingestion_id"], "Agent: Sending the call over.")
    store_segment_transcript(conn, second["ingestion_id"], "Agent: I have the call now.")
    transcript, _, metadata = combined_group_transcript(conn, group_id)
    assert metadata["is_transfer"] is True
    assert metadata["two_agent_conversation"] is True
    assert metadata["agent_usernames"] == ["sales", "closer"]
    assert metadata["transfer_ext"] == "Transferred call; two agents speaking during handoff"
    assert "agent=sales" in transcript
    assert "agent=closer" in transcript
    conn.close()


def test_duplicate_ingestion_is_idempotent(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    row, metadata = _recording(conn, 1, linkedid="conversation-1")
    first = assign_recording_to_group(conn, row, metadata)[0]
    second = assign_recording_to_group(conn, row, metadata)[0]
    assert first == second
    assert conn.execute("SELECT COUNT(*) FROM CallGroupRecordings").fetchone()[0] == 1
    conn.close()


def test_late_segment_reopens_same_group_and_combines_in_time_order(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    late, late_meta = _recording(
        conn, 2, start=BASE + timedelta(minutes=2), linkedid="conversation-1"
    )
    group_id = assign_recording_to_group(conn, late, late_meta)[0]
    store_segment_transcript(conn, late["ingestion_id"], "second")
    conn.execute("UPDATE CallGroups SET group_status='completed' WHERE call_group_id=?", (group_id,))
    conn.commit()
    early, early_meta = _recording(conn, 1, start=BASE, linkedid="conversation-1")
    assert assign_recording_to_group(conn, early, early_meta)[0] == group_id
    store_segment_transcript(conn, early["ingestion_id"], "first")
    transcript, rows, _ = combined_group_transcript(conn, group_id)
    assert [row["record_id"] for row in rows] == ["1", "2"]
    assert transcript.index("first") < transcript.index("second")
    assert conn.execute(
        "SELECT group_status FROM CallGroups WHERE call_group_id=?", (group_id,)
    ).fetchone()[0] == "accumulating"
    conn.close()


def test_missing_fallback_values_are_isolated(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    first, meta1 = _recording(conn, 1, phone=None, agent=None, start=None)
    second, meta2 = _recording(conn, 2, phone=None, agent=None, start=None)
    first_group, reason = assign_recording_to_group(conn, first, meta1)
    second_group = assign_recording_to_group(conn, second, meta2)[0]
    assert first_group != second_group
    assert "missing" in reason
    conn.close()


def test_standalone_dashboard_upload_is_ready_immediately(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    recording = tmp_path / "upload.mp3"
    recording.write_bytes(b"audio")
    db.enqueue_local_recording(
        conn, queue_id="upload-1", filename="upload.mp3",
        local_path=recording, size=5, metadata={},
    )
    row = conn.execute(
        "SELECT * FROM IngestedRecordings WHERE source_call_id=?", ("upload-1",)
    ).fetchone()
    group_id = assign_recording_to_group(conn, row, {})[0]
    ready_after = conn.execute(
        "SELECT ready_after FROM CallGroups WHERE call_group_id=?", (group_id,)
    ).fetchone()[0]
    assert parse_timestamp(ready_after) <= datetime.now(timezone.utc)
    conn.close()


def test_multipart_segments_use_declared_order_and_whisper_timestamps(tmp_path, monkeypatch):
    conn = _database(tmp_path, monkeypatch)
    group_id = None
    for number in (3, 1, 2):
        row, metadata = _recording(conn, number, start=None, linkedid="multipart-1")
        conn.execute(
            "UPDATE IngestedRecordings SET segment_number=?, total_segments=3 WHERE ingestion_id=?",
            (number, row["ingestion_id"]),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM IngestedRecordings WHERE ingestion_id=?", (row["ingestion_id"],)).fetchone()
        current_group = assign_recording_to_group(conn, row, metadata)[0]
        group_id = group_id or current_group
        assert current_group == group_id
        result = SimpleNamespace(
            provider="whisper_api", model="small.en", language="en", confidence=None,
            fallback_used=False,
            segments_as_dicts=lambda n=number: [
                {"speaker": "A", "text": f"declared segment {n}", "start": 0, "end": 5}
            ],
        )
        store_segment_transcript(conn, row["ingestion_id"], f"declared segment {number}", result)

    transcript, rows, _ = combined_group_transcript(conn, group_id)
    assert [row["segment_number"] for row in rows] == [1, 2, 3]
    assert transcript.index("declared segment 1") < transcript.index("declared segment 2")
    assert transcript.index("declared segment 2") < transcript.index("declared segment 3")
    assert "[00:00:00] Speaker A: declared segment 1" in transcript
    assert "[00:00:05] Speaker A: declared segment 2" in transcript
    assert "[00:00:10] Speaker A: declared segment 3" in transcript
    conn.close()
