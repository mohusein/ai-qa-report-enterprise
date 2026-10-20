from datetime import datetime, timezone

import db
import ingestion.vicidial_connector as connector_module
from ingestion.vicidial_connector import (
    VicidialRecording,
    VicidialRecordingConnector,
    _safe_recording_url,
    _sql_identifier,
    _rewrite_recording_url,
)


def test_source_schema_identifiers_are_validated():
    assert _sql_identifier("recording_log", required=True) == "`recording_log`"
    assert _sql_identifier("", required=False) is None
    try:
        _sql_identifier("recording_log; DROP TABLE x", required=True)
        assert False, "Unsafe schema identifier should be rejected"
    except ValueError:
        pass


class FakeSourceConnection:
    def close(self):
        pass


def test_archive_url_restriction(monkeypatch):
    monkeypatch.setattr(connector_module.config, "VICIDIAL_URL_REWRITE_RULES", "{}")
    monkeypatch.setattr(
        connector_module,
        "VICIDIAL_RECORDING_BASE_URL",
        "http://192.168.9.29/archive/",
    )
    allowed = "http://192.168.9.29/archive/2026-06-25/call.mp3"
    assert _safe_recording_url(allowed) == allowed

    try:
        _safe_recording_url("http://example.com/archive/call.mp3")
        assert False, "Unexpected host should be rejected"
    except ValueError:
        pass


def test_recording_url_rewrite_is_configurable(monkeypatch):
    monkeypatch.setattr(
        connector_module.config,
        "VICIDIAL_URL_REWRITE_RULES",
        '{"192.168.0.28":"206.80.213.28"}',
    )
    assert _rewrite_recording_url(
        "http://192.168.0.28/archive/call.mp3"
    ) == "http://206.80.213.28/archive/call.mp3"


def test_invalid_recording_url_rewrite_configuration(monkeypatch):
    monkeypatch.setattr(connector_module.config, "VICIDIAL_URL_REWRITE_RULES", "[]")
    try:
        _rewrite_recording_url("http://example.test/archive/call.mp3")
        assert False, "Non-object rewrite configuration should fail closed"
    except ValueError:
        pass


def test_vicidial_download_enters_existing_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(connector_module, "INGEST_DIR", tmp_path / "audio")
    monkeypatch.setattr(connector_module, "VICIDIAL_MAX_DOWNLOADS_PER_RUN", 10)
    monkeypatch.setattr(connector_module.config, "ENABLE_VICIDIAL_FTP_RECORDINGS", False)
    connector = VicidialRecordingConnector()
    monkeypatch.setattr(connector, "connect_source", lambda: FakeSourceConnection())
    recording = VicidialRecording(
        recording_id="3183298916",
        filename="20260625-145132_3183298916-all.mp3",
        location=(
            "http://192.168.9.29/archive/2026-06-25/"
            "20260625-145132_3183298916-all.mp3"
        ),
        start_time=datetime(2026, 6, 25, 14, 51, 32, tzinfo=timezone.utc),
        length_in_sec=120,
        lead_id="123",
        agent_username="agent1",
        vicidial_id="call-1",
        raw_disposition="XFER", canonical_disposition="TRANSFERRED",
        disposition_resolution_status="RESOLVED", qa_disposition_eligible=True,
    )
    monkeypatch.setattr(connector, "discover", lambda source: [recording])

    def fake_download(location, destination):
        destination.write_bytes(b"fake-mp3")
        return 8

    monkeypatch.setattr(connector, "_download", fake_download)

    first = connector.sync_once()
    second = connector.sync_once()
    assert first["downloaded"] == 1
    assert second["downloaded"] == 0

    conn = db.get_connection()
    row = conn.execute("SELECT * FROM IngestedRecordings").fetchone()
    conn.close()
    assert row["source"] == "vicidial_recording_log"
    assert row["source_call_id"] == "call-1"
    assert row["record_id"] == "3183298916"
    assert row["status"] == "queued"
