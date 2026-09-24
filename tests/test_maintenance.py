from datetime import datetime, timedelta, timezone

import db
import maintenance


def test_cleanup_is_dry_run_then_deletes(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    monkeypatch.setattr(maintenance, "INGEST_DIR", audio_dir)
    recording = audio_dir / "call.mp3"
    recording.write_bytes(b"audio")

    db.init_db()
    conn = db.get_connection()
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source, remote_path, filename, remote_size, remote_modified_at,
            local_path, status, discovered_at, updated_at)
           VALUES ('test','/call.mp3','call.mp3',5,1,?,'completed',?,?)""",
        (str(recording), old, old),
    )
    conn.commit()
    conn.close()

    assert maintenance.cleanup_local_audio(apply=False)["eligible"] == 1
    assert recording.exists()
    assert maintenance.cleanup_local_audio(apply=True)["deleted"] == 1
    assert not recording.exists()
