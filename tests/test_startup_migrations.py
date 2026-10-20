import json

import pytest

import db


def test_postgres_locks_before_schema_and_rolls_back_failure(monkeypatch):
    class Connection:
        backend = "postgres"
        events = []

        def execute(self, sql):
            self.events.append(sql)

        def executescript(self, sql):
            self.events.append("schema")
            raise RuntimeError("schema failed")

        def rollback(self):
            self.events.append("rollback")

        def close(self):
            self.events.append("close")

    conn = Connection()
    monkeypatch.setattr(db, "get_connection", lambda: conn)
    with pytest.raises(RuntimeError, match="schema failed"):
        db.init_db()
    assert conn.events == [
        "SELECT pg_advisory_xact_lock(48291037)", "schema", "rollback", "close"
    ]


def test_completed_historical_migrations_are_not_repeated(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "startup.db")
    db.init_db()

    def unexpected(conn):
        raise AssertionError("Completed historical migration ran again")

    monkeypatch.setattr(db, "_backfill_dispositions", unexpected)
    monkeypatch.setattr(db, "_backfill_final_results", unexpected)
    db.init_db()
    conn = db.get_connection()
    try:
        versions = {row[0] for row in conn.execute("SELECT migration_version FROM SchemaMigrations")}
        assert versions == {"numeric-score-v2", "disposition-backfill-v1"}
    finally:
        conn.close()


def test_lead_id_backfill_ignores_bad_metadata_and_preserves_existing_ids(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "leads.db")
    db.init_db()
    conn = db.get_connection()
    try:
        for index, (metadata, lead_id) in enumerate([
            (json.dumps({"lead_id": " 123 "}), None),
            ("bad json", None), ("[]", None), ("null", None),
            (json.dumps({"lead_id": "replacement"}), "original"),
        ]):
            conn.execute(
                "INSERT INTO IngestedRecordings "
                "(source,remote_path,filename,remote_size,remote_modified_at,metadata_json,lead_id,discovered_at,updated_at) "
                "VALUES ('test',?, 'call.mp3',1,1,?,?,?,?)",
                (str(index), metadata, lead_id, db.utc_now(), db.utc_now()),
            )
        report = db._backfill_lead_ids(conn)
        assert report == {"inspected": 4, "changed": 1}
        assert [row[0] for row in conn.execute("SELECT lead_id FROM IngestedRecordings ORDER BY ingestion_id")] == [
            "123", None, None, None, "original"
        ]
    finally:
        conn.close()


def test_claim_returns_current_token_and_cannot_claim_same_recording_twice(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "claim.db")
    db.init_db()
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO IngestedRecordings "
            "(source,remote_path,filename,remote_size,remote_modified_at,status,local_path,discovered_at,updated_at) "
            "VALUES ('test','one','call.mp3',1,1,'queued','call.mp3',?,?)",
            (db.utc_now(), db.utc_now()),
        )
        conn.commit()
        claimed = db.claim_ingestion_batch(conn, 1, 3)
        assert len(claimed) == 1
        row = claimed[0]
        assert row["status"] == "transcribing"
        assert row["processing_attempts"] == 1
        assert row["processing_token"]
        assert db.claim_ingestion_batch(conn, 1, 3) == []
        assert not db.requeue_ingestion(conn, row["ingestion_id"], "offline", 30, processing_token="expired")
        assert db.requeue_ingestion(conn, row["ingestion_id"], "offline", 30, processing_token=row["processing_token"])
        current = conn.execute(
            "SELECT status,processing_token,processing_attempts FROM IngestedRecordings"
        ).fetchone()
        assert tuple(current) == ("queued", None, 0)
    finally:
        conn.close()
