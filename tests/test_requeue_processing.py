from datetime import datetime, timedelta, timezone

import db
from requeue_processing import requeue_interrupted_processing


def test_recovery_requeues_only_expired_claims(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "recovery.db")
    db.init_db()
    conn = db.get_connection()
    try:
        stale = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        for index, updated in enumerate([stale, db.utc_now()]):
            conn.execute(
                "INSERT INTO IngestedRecordings "
                "(source,remote_path,filename,remote_size,remote_modified_at,status,processing_token,"
                "processing_attempts,discovered_at,updated_at) "
                "VALUES ('test',?,'call.mp3',1,1,'transcribing',?,1,?,?)",
                (str(index), f"token-{index}", updated, updated),
            )
        conn.commit()
    finally:
        conn.close()

    assert requeue_interrupted_processing(stale_minutes=30) == 1
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT status,processing_token,processing_attempts FROM IngestedRecordings ORDER BY ingestion_id"
        ).fetchall()
        assert tuple(rows[0]) == ("queued", None, 0)
        assert tuple(rows[1]) == ("transcribing", "token-1", 1)
    finally:
        conn.close()
