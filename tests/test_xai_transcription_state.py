from datetime import datetime, timedelta, timezone

import db


def _insert(conn, status="queued", transcription_status="pending", updated_at=None):
    now = updated_at or db.utc_now()
    remote_path = f"remote-{status}-{transcription_status}-{now}"
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source,remote_path,filename,remote_size,remote_modified_at,stable_observations,status,
            transcription_status,local_path,discovered_at,updated_at)
           VALUES ('test',?,'call.mp3',1,1,2,?,?,?, ?,?)""",
        (remote_path, status, transcription_status, "call.mp3", now, now),
    )
    conn.execute("UPDATE IngestedRecordings SET processing_token='test-owner' WHERE status='transcribing'")
    conn.commit()
    return conn.execute("SELECT ingestion_id FROM IngestedRecordings").fetchone()[0]


def test_claim_sets_processing_and_completed_is_not_reclaimed(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "state.db")
    db.init_db()
    conn = db.get_connection()
    pending = _insert(conn)
    _insert(conn, status="completed", transcription_status="completed")
    rows = db.claim_ingestion_batch(conn, 10, 3)
    assert [row["ingestion_id"] for row in rows] == [pending]
    row = conn.execute(
        "SELECT status,transcription_status,processing_attempts FROM IngestedRecordings WHERE ingestion_id=?",
        (pending,),
    ).fetchone()
    assert tuple(row) == ("transcribing", "processing", 1)
    conn.close()


def test_retry_and_stale_recovery_are_durable(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "recovery.db")
    db.init_db()
    conn = db.get_connection()
    ingestion_id = _insert(conn, status="transcribing", transcription_status="processing")
    db.requeue_ingestion(conn, ingestion_id, "temporary provider failure", 5, processing_token="test-owner")
    row = conn.execute(
        "SELECT status,transcription_status,next_attempt_at FROM IngestedRecordings WHERE ingestion_id=?",
        (ingestion_id,),
    ).fetchone()
    assert row["status"] == "queued"
    assert row["transcription_status"] == "retryable_failed"
    assert row["next_attempt_at"]

    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    conn.execute(
        "UPDATE IngestedRecordings SET status='transcribing',transcription_status='processing',updated_at=? WHERE ingestion_id=?",
        (old, ingestion_id),
    )
    conn.commit()
    assert db.recover_stale_processing(conn, 30) == 1
    status = conn.execute(
        "SELECT status,transcription_status FROM IngestedRecordings WHERE ingestion_id=?",
        (ingestion_id,),
    ).fetchone()
    assert tuple(status) == ("queued", "retryable_failed")
    conn.close()


def test_stale_owner_cannot_requeue_or_heartbeat_recovered_work(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "owner.db")
    db.init_db()
    conn = db.get_connection()
    try:
        ingestion_id = _insert(conn)
        claim = db.claim_ingestion_batch(conn, 1, 3)[0]
        owner = claim["processing_token"]
        assert owner
        assert not db.requeue_ingestion(conn, ingestion_id, "wrong worker", 5, processing_token="wrong-token")
        assert db.refresh_ingestion_heartbeat(conn, ingestion_id, owner)
        old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        conn.execute("UPDATE IngestedRecordings SET updated_at=? WHERE ingestion_id=?", (old, ingestion_id))
        conn.commit()
        assert db.recover_stale_processing(conn, 30) == 1
        assert not db.refresh_ingestion_heartbeat(conn, ingestion_id, owner)
        assert not db.requeue_ingestion(conn, ingestion_id, "old worker", 5, processing_token=owner)
        current = conn.execute("SELECT status,transcription_status,processing_token FROM IngestedRecordings WHERE ingestion_id=?", (ingestion_id,)).fetchone()
        assert tuple(current) == ("queued", "retryable_failed", None)
    finally:
        conn.close()
