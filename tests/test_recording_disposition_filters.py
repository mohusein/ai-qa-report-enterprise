import inspect
import json
import sqlite3

import pytest

import api.main as api
from api.dashboard_performance import dashboard_snapshot
from db import SQLITE_SCHEMA


def calls(**filters):
    values = {name: parameter.default.default
              for name, parameter in inspect.signature(api.calls).parameters.items()}
    return api.calls(**(values | filters))


@pytest.fixture
def records(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(SQLITE_SCHEMA)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(api, "fetch_rows", lambda sql, params=(): [dict(row) for row in connection.execute(sql, params)])
    dashboard_snapshot.clear()
    def add(identifier, metadata=None, **columns):
        connection.execute("INSERT OR IGNORE INTO CallEvaluations "
                           "(evaluation_id,call_uuid,call_group_id,overall_status,final_result,call_timestamp,call_date) "
                           "VALUES (?,?,?,'PASS','PASS',?,'2026-10-01')",
                           (identifier, str(identifier), str(identifier), f"2026-10-01T00:{identifier:02}:00"))
        fields = dict(source="vicidial_blue", remote_path=str(connection.total_changes), filename="test.mp3",
                      call_group_id=str(identifier), remote_size=1, remote_modified_at=1,
                      discovered_at="2026-10-01", updated_at="2026-10-01",
                      metadata_json=json.dumps(metadata or {}), **columns)
        connection.execute("INSERT INTO IngestedRecordings (" + ",".join(fields) + ") VALUES (" +
                           ",".join("?" for _ in fields) + ")", tuple(fields.values()))
        dashboard_snapshot.clear()
    yield add
    dashboard_snapshot.clear()
    connection.close()


def test_stored_dispositions_are_filtered_and_returned_without_metadata_overwrite(records):
    records(1, {"raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED",
                "disposition_resolution_status": "STALE", "disposition_source_call_id": "stale"},
            raw_disposition="XFERNA", canonical_disposition="TRANSFER_NO_PICKUP",
            disposition_resolution_status="RESOLVED", disposition_description="No pickup",
            disposition_source_call_id="verified", disposition_source_table="vicidial_closer_log")
    records(2, raw_disposition="XFER", canonical_disposition="TRANSFERRED", disposition_resolution_status="RESOLVED")
    response = calls(raw_disposition="xferna", canonical_disposition="transfer_no_pickup",
                     disposition_resolution_status="resolved")
    assert response["total"] == 1
    row = response["items"][0]
    assert row["evaluation_id"] == 1
    assert row["raw_disposition"] == "XFERNA"
    assert row["canonical_disposition"] == "TRANSFER_NO_PICKUP"
    assert row["disposition_resolution_status"] == "RESOLVED"
    assert row["disposition_source_call_id"] == "verified"
    assert row["disposition_source_table"] == "vicidial_closer_log"
    assert row["disposition_description"] == "No pickup"


@pytest.mark.parametrize("alias", ["raw_disposition", "transfer_status", "disposition"])
def test_legacy_options_match_the_returned_rows(records, alias):
    records(1, {alias: "XFER", "canonical_disposition": "TRANSFERRED", "source_table": "legacy",
                "source_call_id": "77"})
    response = calls(raw_disposition="XFER", canonical_disposition="TRANSFERRED",
                     disposition_resolution_status="LEGACY_UNKNOWN")
    assert response["total"] == 1
    assert response["items"][0]["raw_disposition"] == "XFER"
    assert response["items"][0]["disposition_resolution_status"] == "LEGACY_UNKNOWN"
    assert response["items"][0]["disposition_source_table"] == "legacy"
    assert response["items"][0]["disposition_source_call_id"] == "77"


def test_dispositions_are_exact_and_paginate_after_filtering(records):
    records(1, raw_disposition="XFER")
    records(2, raw_disposition="XFERNA")
    records(3, raw_disposition="XFER")
    records(3, {"raw_disposition": "XFERNA"})  # secondary segment must not duplicate the call
    response = calls(raw_disposition="XFER", limit=1, offset=1)
    assert response["total"] == 2
    assert [row["evaluation_id"] for row in response["items"]] == [1]
    assert calls(raw_disposition="XFER%")["total"] == 0
    assert calls(raw_disposition="XFER", date_from="2026-10-02")["total"] == 0


def test_no_disposition_is_not_reported_as_a_transfer(records):
    records(1)
    assert calls()["items"][0]["raw_disposition"] is None
