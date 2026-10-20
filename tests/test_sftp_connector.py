from datetime import datetime, timezone
from types import SimpleNamespace

import db
import ingestion.sftp_connector as connector_module
from ingestion.sftp_connector import RemoteRecording, SFTPRecordingConnector, sha256_file


@pytest.fixture(autouse=True)
def dialer_config(monkeypatch):
    monkeypatch.setattr(connector_module, "DIALER_SERVERS", {
        key: {"name": key, "root": "/archive", "program": "VA"}
        for key in ["server_a", "server_b"]
    })


class FakeSFTP:
    def __init__(self, payload: bytes):
        self.payload = payload

    def stat(self, remote_path):
        return SimpleNamespace(st_size=len(self.payload), st_mtime=1)

    def stat(self, remote_path):
        return SimpleNamespace(st_size=len(self.payload), st_mtime=1)

    def get(self, remote_path, local_path):
        with open(local_path, "wb") as handle:
            handle.write(self.payload)


def test_two_unchanged_observations_download_once(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(connector_module, "INGEST_DIR", tmp_path / "audio")
    monkeypatch.setattr(connector_module, "SFTP_MIN_FILE_AGE_SECONDS", 1)
    monkeypatch.setattr(connector_module, "SFTP_MAX_DOWNLOADS_PER_RUN", 10)

    filename = "20260714-074726_3696729_7634538581_VA_V7140747160003696729_gborrego-all.mp3"
    remote = RemoteRecording(
        path=f"/home/archive/2026-07-14/{filename}",
        filename=filename,
        size=9,
        modified_at=1,
    )
    connector = SFTPRecordingConnector("Red Vici")
    connector.sftp = FakeSFTP(b"test-data")
    monkeypatch.setattr(connector, "discover", lambda now=None: [remote])

    now = datetime(2026, 7, 14, 12, tzinfo=timezone.utc)
    first = connector.sync_once(now)
    second = connector.sync_once(now)
    third = connector.sync_once(now)

    assert first["downloaded"] == 0
    assert second["downloaded"] == 1
    assert third["downloaded"] == 0
    downloaded = next((tmp_path / "audio").glob("*.mp3"))
    assert sha256_file(downloaded)

    conn = db.get_connection()
    row = conn.execute("SELECT * FROM IngestedRecordings").fetchone()
    conn.close()
    assert row["status"] == "queued"
    assert row["source_call_id"] == "V7140747160003696729"


def test_source_name_keeps_recording_servers_separate(monkeypatch):
    monkeypatch.setattr(connector_module, "DIALER_SERVERS", {
        "server_a": {"name": "server_a", "root": "/recordings/a", "program": "VA"},
        "server_b": {"name": "server_b", "root": "/recordings/b", "program": "DEBT"},
    })
    first = SFTPRecordingConnector("server_a")
    second = SFTPRecordingConnector("server_b")
    assert first.source_name == "server_a"
    assert second.source_name == "server_b"
