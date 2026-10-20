from datetime import datetime, timedelta, timezone

import db


def _insert_downloaded(conn, call_id, local_path):
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source, remote_path, filename, source_call_id, remote_size,
            remote_modified_at, local_path, status, discovered_at, updated_at)
           VALUES (?, ?, ?, ?, 10, 1, ?, 'downloaded', ?, ?)""",
        ("test", f"/remote/{call_id}.mp3", f"{call_id}.mp3", call_id,
         str(local_path), now, now),
    )
    conn.commit()


def test_claim_batch_prevents_second_claim(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    _insert_downloaded(conn, "call-1", tmp_path / "call-1.mp3")

    first = db.claim_ingestion_batch(conn, 10, 3)
    second = db.claim_ingestion_batch(conn, 10, 3)

    assert len(first) == 1
    assert first[0]["processing_token"]
    assert second == []
    assert conn.execute("SELECT status FROM IngestedRecordings").fetchone()[0] == "transcribing"
    conn.close()


def test_stale_processing_is_recovered(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    _insert_downloaded(conn, "call-2", tmp_path / "call-2.mp3")
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    conn.execute("UPDATE IngestedRecordings SET status='processing', updated_at=?", (old,))
    conn.commit()

    assert db.recover_stale_processing(conn, 30) == 1
    assert conn.execute("SELECT status FROM IngestedRecordings").fetchone()[0] == "queued"
    conn.close()


def test_dashboard_upload_uses_durable_worker_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    conn = db.get_connection()
    recording = tmp_path / "queued.mp3"
    recording.write_bytes(b"audio")
    db.enqueue_local_recording(
        conn,
        queue_id="upload-1",
        filename="call.mp3",
        local_path=recording,
        size=5,
        metadata={
            "agent_name": "Agent", "interaction_id": "upload-conversation-1",
            "record_id": "segment-1", "total_segments": 2,
        },
    )
    row = conn.execute(
        "SELECT source, status, local_path FROM IngestedRecordings"
    ).fetchone()
    conn.close()
    assert tuple(row) == ("dashboard_upload", "queued", str(recording))
    conn = db.get_connection()
    identifiers = conn.execute(
        "SELECT source_interaction_id, record_id FROM IngestedRecordings"
    ).fetchone()
    conn.close()
    assert tuple(identifiers) == ("upload-conversation-1", "segment-1")
