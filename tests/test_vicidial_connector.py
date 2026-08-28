from datetime import datetime, timezone

import db
import ingestion.vicidial_connector as connector_module
from ingestion.vicidial_connector import (
    VicidialRecording,
    VicidialRecordingConnector,
    _safe_recording_url,
    _sql_identifier,
    _rewrite_recording_url,
    build_ftp_path,
    source_route,
)
import pytest
from dispositions import normalize_disposition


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
        raw_disposition="XFER",
        canonical_disposition="TRANSFERRED",
        disposition_resolution_status="RESOLVED",
        qa_disposition_eligible=True,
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


@pytest.mark.parametrize(("raw", "expected_status"), [
    ("XFERNA", "excluded_non_xfer"),
    ("HH", "excluded_non_xfer"),
    (None, "disposition_unresolved"),
])
def test_non_xfer_can_never_enter_download_or_grading_queue(
    tmp_path, monkeypatch, raw, expected_status
):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(connector_module, "INGEST_DIR", tmp_path / "audio")
    connector = VicidialRecordingConnector()
    monkeypatch.setattr(connector, "connect_source", lambda: FakeSourceConnection())
    recording = VicidialRecording(
        recording_id="excluded-1", filename="call.mp3", location="unused",
        start_time=datetime(2026, 8, 25, tzinfo=timezone.utc), length_in_sec=60,
        lead_id="10", agent_username="agent", vicidial_id="call-10",
        raw_disposition=raw,
        canonical_disposition=("DISPOSITION_UNRESOLVED" if raw is None else raw),
        disposition_resolution_status=("UNRESOLVED" if raw is None else "RESOLVED"),
        qa_disposition_eligible=False,
    )
    monkeypatch.setattr(connector, "discover", lambda source: [recording])
    monkeypatch.setattr(
        connector, "_download",
        lambda *_: pytest.fail("excluded disposition reached the download path"),
    )
    stats = connector.sync_once()
    assert stats["downloaded"] == 0
    assert stats["disposition_excluded"] == 1
    connection = db.get_connection()
    row = connection.execute("SELECT status FROM IngestedRecordings").fetchone()
    connection.close()
    assert row["status"] == expected_status


@pytest.mark.parametrize(("source", "expected"), [
    ("red", "/RecordingsVA/2026-08-15/call-123.mp3"),
    ("green", "/recordings/2026-08-19/call-123.mp3"),
    ("blue", "/recordings/2026-08-19/call-123.mp3"),
])
def test_source_routing_and_dynamic_ftp_paths(source, expected):
    route = source_route(source)
    day = 15 if source == "red" else 19
    assert route["color"].casefold() == source
    assert build_ftp_path(route, datetime(2026, 8, day), "call-123.mp3") == expected


def test_unknown_source_is_never_guessed():
    assert source_route("yellow") is None


@pytest.mark.parametrize("source", ["red", "green", "blue"])
@pytest.mark.parametrize("filename", ["../secret.mp3", "folder/call.mp3", ".."])
def test_ftp_path_traversal_is_rejected_for_every_source(source, filename):
    with pytest.raises(ValueError):
        build_ftp_path(source_route(source), datetime(2026, 8, 19), filename)


@pytest.mark.parametrize("source", ["red", "green", "blue"])
def test_missing_ftp_credentials_are_source_specific_and_sanitized(tmp_path, source):
    route = {**source_route(source), "ftp_username": "", "ftp_password": "secret-value"}
    connector = VicidialRecordingConnector(source, route)
    with pytest.raises(RuntimeError) as caught:
        connector._download_ftp(route["ftp_root"] + "/2026-08-19/call.mp3", tmp_path / "x.part")
    assert source.title() in str(caught.value)
    assert "secret-value" not in str(caught.value)


def test_interrupted_ftp_transfer_has_sanitized_error(tmp_path, monkeypatch):
    class BrokenFTP:
        def connect(self, *args, **kwargs): pass
        def login(self, *args, **kwargs): pass
        def set_pasv(self, *args): pass
        def retrbinary(self, command, callback):
            callback(b"partial")
            raise TimeoutError("server password must never leak")
        def quit(self): pass
        def close(self): pass
    route = {**source_route("red"), "ftp_username": "reader", "ftp_password": "top-secret"}
    monkeypatch.setattr(connector_module, "FTP", BrokenFTP)
    connector = VicidialRecordingConnector("red", route)
    with pytest.raises(IOError) as caught:
        connector._download_ftp("/RecordingsVA/2026-08-19/call.mp3", tmp_path / "x.part")
    assert "top-secret" not in str(caught.value)
    assert "server password" not in str(caught.value)


class TransferCursor:
    def __init__(self, connection): self.connection = connection; self.rows = []
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params):
        self.connection.queries.append((sql, params))
        if "ORDER BY `event_time` DESC LIMIT 1" in sql:
            self.rows = [{"status": "XFER", "resolved_at": datetime(2026, 8, 19)}]
        elif "ORDER BY `call_date` DESC LIMIT 1" in sql:
            self.rows = []
        elif "FROM vicidial_agent_log" in sql:
            self.rows = [
                {"lead_id": 10, "uniqueid": "call-10", "user": "agent",
                 "user_group": "team", "campaign_id": "VA", "list_id": 4,
                 "status": "XFER", "call_date": datetime(2026, 8, 19),
                 "closecallid": None, "agent_name": "Amina Hassan",
                 "lead_first_name": "Siobhan", "lead_last_name": "Nguyen"},
                {"lead_id": 11, "uniqueid": "call-11", "user": "agent",
                 "user_group": "team", "campaign_id": "EXCLUDED", "list_id": 5,
                 "status": "XFER", "call_date": datetime(2026, 8, 19),
                 "closecallid": None, "agent_name": "Amina Hassan",
                 "lead_first_name": "Other", "lead_last_name": "Lead"},
            ]
        elif "FROM recording_log" in sql:
            self.rows = [{"recording_id": 99, "filename": "call.mp3",
                          "location": "unused", "user": "agent",
                          "start_time": datetime(2026, 8, 19), "end_time": None,
                          "length_in_sec": 42, "vicidial_id": "call-10", "lead_id": 10}]
        elif "FROM vicidial_list" in sql:
            self.rows = [{"source_id": "source", "vendor_lead_code": "vendor", "list_id": 4}]
        else:
            self.rows = []
    def fetchall(self): return self.rows
    def fetchone(self): return self.rows[0] if self.rows else None


class TransferConnection:
    def __init__(self): self.queries = []
    def cursor(self): return TransferCursor(self)


class ResolutionCursor:
    def __init__(self, rows): self.rows_by_table = rows; self.rows = []
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params):
        table = next(name for name in self.rows_by_table if f"`{name}`" in sql)
        self.rows = self.rows_by_table[table]
        assert "phone_number" not in sql
        assert params == ("call-10", "10")
    def fetchone(self): return self.rows[0] if self.rows else None


class ResolutionConnection:
    def __init__(self, rows): self.rows = rows
    def cursor(self): return ResolutionCursor(self.rows)


def test_closer_final_status_overrides_earlier_outbound_xfer():
    connection = ResolutionConnection({
        "vicidial_closer_log": [{"status": "XFERNA", "resolved_at": datetime(2026, 8, 25)}],
        "vicidial_log": [{"status": "XFER", "resolved_at": datetime(2026, 8, 25)}],
        "vicidial_agent_log": [],
    })
    result = VicidialRecordingConnector._resolve_final_disposition(
        connection, lead_id="10", source_call_id="call-10"
    )
    assert result["status"] == "XFERNA"
    assert result["source_table"] == "vicidial_closer_log"


def test_unmatched_call_is_disposition_unresolved():
    connection = ResolutionConnection({
        "vicidial_closer_log": [], "vicidial_log": [], "vicidial_agent_log": [],
    })
    result = VicidialRecordingConnector._resolve_final_disposition(
        connection, lead_id="10", source_call_id="call-10"
    )
    assert result["status"] is None
    assert normalize_disposition(result["status"]).canonical_code == "DISPOSITION_UNRESOLVED"


def test_transfer_selection_is_xfer_only_and_honors_campaign_exclusions(monkeypatch):
    monkeypatch.setattr(connector_module.config, "VICIDIAL_TRACKED_DISPOSITIONS", ("XFER",))
    monkeypatch.setattr(connector_module.config, "VICIDIAL_EXCLUDED_CAMPAIGNS", ("EXCLUDED",))
    monkeypatch.setattr(connector_module.config, "VICIDIAL_ENABLED_CAMPAIGNS", ())
    connection = TransferConnection()
    rows = VicidialRecordingConnector("red", source_route("red"))._discover_transferred_recordings(connection)
    assert len(rows) == 1
    assert rows[0].transfer_status == "XFER"
    assert rows[0].list_id == "4"
    transfer_queries = [(sql, params) for sql, params in connection.queries if "UPPER(TRIM(calls.status))" in sql]
    assert transfer_queries
    assert all(params[1:] == ("XFER",) for _, params in transfer_queries)
    assert rows[0].agent_name == "Amina Hassan"
    assert rows[0].customer_name == "Siobhan Nguyen"
    transfer_sql = transfer_queries[0][0]
    assert "LEFT JOIN vicidial_users" in transfer_sql
    assert "LEFT JOIN vicidial_list" in transfer_sql


def test_recording_match_uses_uniqueid_even_when_lead_id_is_zero():
    connection = TransferConnection()
    row = VicidialRecordingConnector._find_recording(connection, "call-10")
    assert row["recording_id"] == 99
    sql, params = next((q for q in connection.queries if "FROM recording_log" in q[0]))
    assert "lead_id" not in sql.split("WHERE", 1)[1]
    assert params == ("call-10",)


def test_http_is_attempted_before_ftp_fallback(tmp_path, monkeypatch):
    route = {**source_route("green"), "ftp_username": "reader", "ftp_password": "secret"}
    connector = VicidialRecordingConnector("green", route)
    attempts = []
    def fail_http(url, destination):
        attempts.append(("http", url))
        raise TimeoutError()
    def pass_ftp(path, destination):
        attempts.append(("ftp", path))
        destination.write_bytes(b"ID3audio")
        return 8
    monkeypatch.setattr(connector, "_download_url", fail_http)
    monkeypatch.setattr(connector, "_download_ftp", pass_ftp)
    recording = VicidialRecording(
        recording_id="1", filename="call", location="http://192.168.0.25/archive/call",
        start_time=datetime(2026, 8, 19), length_in_sec=10, lead_id="0",
        agent_username="agent", vicidial_id="call-10",
    )
    size, method, path = connector._retrieve(recording, recording.start_time, tmp_path / "x.part")
    assert size == 8 and method == "FTP"
    assert attempts[0] == ("http", "http://67.132.250.181/archive/call")
    assert attempts[1][1] == "/recordings/2026-08-19/call.mp3"
    assert path.endswith("call.mp3")


def test_html_response_is_rejected_as_non_audio(tmp_path):
    path = tmp_path / "bad.mp3"
    path.write_bytes(b"<!doctype html><title>not found</title>")
    with pytest.raises(IOError):
        VicidialRecordingConnector._validate_audio(path)


@pytest.mark.parametrize("color", ["red", "green", "blue"])
def test_client_resolution_does_not_inject_a_calibration(monkeypatch, color):
    monkeypatch.setattr(connector_module.config, "VICIDIAL_CLIENT_MAPPING_JSON", "{}")
    resolved = connector_module.resolve_source_metadata({}, source_route(color))
    assert "database_program" not in resolved
    assert "calibration_hint" not in resolved


@pytest.mark.parametrize("color", ["red", "green", "blue"])
def test_connector_uses_stable_source_dialer_identifier(color):
    connector = VicidialRecordingConnector(color, source_route(color))
    assert connector.source_name == f"vicidial_{color}"


def test_client_mapping_keeps_dialer_grading_calibration(monkeypatch):
    monkeypatch.setattr(
        connector_module.config, "VICIDIAL_CLIENT_MAPPING_JSON",
        '{"campaign_id":{"CAMPAIGN":{"client_name":"Example Client"}}}',
    )
    resolved = connector_module.resolve_source_metadata(
        {"campaign_id": "CAMPAIGN"}, source_route("green")
    )
    assert resolved["client_name"] == "Example Client"
    assert "database_program" not in resolved
