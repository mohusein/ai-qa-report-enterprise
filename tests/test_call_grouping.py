from datetime import datetime, timedelta, timezone

import db
from ingestion.call_grouping import (
    assign_recording_to_group, combined_group_transcript, store_segment_transcript,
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
    assert assign_recording_to_group(conn, first, meta1)[0] == \
        assign_recording_to_group(conn, second, meta2)[0]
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
