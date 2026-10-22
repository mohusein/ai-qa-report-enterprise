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


def test_old_backlog_drains_despite_continuous_new_arrivals(tmp_path, monkeypatch):
    monkeypatch.setattr(db.config, 'DATABASE_URL', '')
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'fifo.db')
    db.init_db()
    conn = db.get_connection()
    try:
        for i in range(4):
            _insert_downloaded(conn, f'old-{i}', tmp_path / f'old-{i}.mp3')
        conn.execute("UPDATE IngestedRecordings SET discovered_at='2026-09-02T00:00:00+00:00'")
        # Include missing call dates: queue fairness uses discovery, not call metadata.
        conn.execute("UPDATE IngestedRecordings SET call_started_at='2026-09-01' WHERE source_call_id='old-1'")
        conn.commit()
        for i in range(4):
            _insert_downloaded(conn, f'new-{i}', tmp_path / f'new-{i}.mp3')
            rows = db.claim_ingestion_batch(conn, 1, 3)
            assert rows[0]['source_call_id'] == f'old-{i}'
        assert len(db.claim_ingestion_batch(conn, 10, 3)) == 4
        assert db.claim_ingestion_batch(conn, 10, 3) == []
    finally:
        conn.close()


def test_queue_diagnostic_is_read_only_and_separates_review_from_work(tmp_path, monkeypatch, capsys):
    import json
    import sqlite3
    import queue_status
    import pytest

    monkeypatch.setattr(db.config, 'DATABASE_URL', '')
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'diagnostic.db')
    db.init_db()
    conn = db.get_connection()
    for key in ('ready', 'delayed', 'exhausted', 'done', 'missing'):
        _insert_downloaded(conn, key, tmp_path / f'{key}.mp3')
    conn.execute("UPDATE IngestedRecordings SET next_attempt_at='9999-01-01' WHERE source_call_id='delayed'")
    conn.execute("UPDATE IngestedRecordings SET processing_attempts=3 WHERE source_call_id='exhausted'")
    conn.execute("UPDATE IngestedRecordings SET transcription_status='completed' WHERE source_call_id='done'")
    conn.execute("UPDATE IngestedRecordings SET local_path='' WHERE source_call_id='missing'")
    conn.execute("INSERT INTO CallEvaluations(call_uuid, final_result, grading_status) VALUES ('held','REVIEW_REQUIRED','REVIEW_REQUIRED')")
    conn.commit()
    conn.execute('PRAGMA query_only=ON')
    report = queue_status.queue_snapshot(conn, 3, db.utc_now())
    assert report['eligible_transcription'] == 1
    assert report['evaluations'][0]['final_result'] == 'REVIEW_REQUIRED'
    assert 'unknown' in report['worker_state']
    with pytest.raises(sqlite3.OperationalError):
        conn.execute('DELETE FROM IngestedRecordings')
    conn.close()
    # main must work without migrating and must leave no database changes.
    monkeypatch.setattr(db, 'init_db', lambda: pytest.fail('Diagnostic attempted migration'))
    capsys.readouterr()
    queue_status.main()
    assert json.loads(capsys.readouterr().out)['eligible_transcription'] == 1
