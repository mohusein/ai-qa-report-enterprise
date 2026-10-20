"""Exercise real SQL, counting, and pagination with misleading metadata."""
import inspect
import json
from contextlib import closing

import pytest

import db
import api.main as api
from api.dashboard_performance import dashboard_snapshot


def calls(**filters):
    values = {name: parameter.default.default
              for name, parameter in inspect.signature(api.calls).parameters.items()}
    return api.calls(**(values | filters))


@pytest.fixture
def recording_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "filters.db")
    db.init_db()
    dashboard_snapshot.clear()
    def add(identifier, metadata=None, *, campaign="DEBT", dialer="vicidial_blue",
            agent="Alex", result="PASS", group=None, **recording):
        group = group or f"group-{identifier}"
        with closing(db.get_connection()) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO CallEvaluations "
                "(evaluation_id,call_uuid,call_group_id,campaign_id,source_dialer,agent_name,"
                "overall_status,final_result,call_date,call_timestamp) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (identifier, f"call-{identifier}", group, campaign, dialer, agent,
                 result, result, "2026-10-01", f"2026-10-01T00:{identifier:02}:00"),
            )
            fields = dict(source=dialer or "vicidial_blue", remote_path=f"recording-{identifier}-{len(recording)}",
                          filename="fixture.mp3", call_group_id=group, remote_size=1,
                          remote_modified_at=1, discovered_at="2026-10-01", updated_at="2026-10-01",
                          metadata_json=json.dumps(metadata or {}), **recording)
            connection.execute("INSERT INTO IngestedRecordings (" + ",".join(fields) + ") VALUES (" +
                               ",".join("?" for _ in fields) + ")", tuple(fields.values()))
            connection.commit()
        dashboard_snapshot.clear()
    yield add
    dashboard_snapshot.clear()


def ids(response):
    return [row["evaluation_id"] for row in response["items"]]


def test_campaign_is_exact_and_uses_the_displayed_authoritative_field(recording_db):
    recording_db(1, {"campaign_id": "old", "calibration": "DEBT"}, campaign="debt")
    recording_db(2, {"campaign_id": "DEBT", "notes": "DEBT"}, campaign="16600_va")
    recording_db(3, {"campaign_id": "idrdebt"}, campaign="idrdebt")
    recording_db(4, {"campaign_id": "DEBT"}, campaign=None)
    recording_db(5, {"campaign": "DEBT"}, campaign=None)
    response = calls(campaign="DeBt")
    assert set(ids(response)) == {1, 4, 5}
    assert response["total"] == 3
    assert {row["campaign_id"].casefold() for row in response["items"]} == {"debt"}
    assert calls(campaign="missing")["total"] == 0


@pytest.mark.parametrize("key,selected,metadata,other", [
    ("dialer", "vicidial_blue", {}, {"notes": "vicidial_blue"}),
    ("agent", "Alex", {}, {"notes": "Alex", "agent_display_name": "Alex"}),
    ("team", "TEAM2", {"team": "TEAM2", "user_group": "TEAM9"}, {"team": "TEAM2A", "notes": "TEAM2"}),
    ("client", "Apex", {"client": "Apex"}, {"client": "Apex Financial", "notes": "Apex"}),
    ("payout_code", "ABC", {"payout_code": "ABC"}, {"payout_code": "ABCD", "notes": "ABC"}),
])
def test_other_dimensions_do_not_search_unrelated_fields(recording_db, key, selected, metadata, other):
    recording_db(1, metadata)
    recording_db(2, other, dialer="vicidial_red", agent="Alexandra")
    response = calls(**{key: selected})
    assert ids(response) == [1]
    assert response["total"] == 1


def test_client_array_is_exact_membership_and_wildcards_are_literal(recording_db):
    recording_db(1, {"client": "Primary", "client_names": ["Primary", "A_%"]})
    recording_db(2, {"client_names": ["A_other"], "notes": "A_%"})
    recording_db(3, {"client": "A_% extra"})
    assert ids(calls(client="a_%")) == [1]


def test_metadata_fallbacks_and_unmapped_options_match_the_display(recording_db):
    recording_db(1, {"dialer": "legacy", "campaign": "legacy", "agent_username": "legacy",
                     "user_group": "legacy", "client_name": "legacy"}, campaign=None, dialer=None, agent=None)
    response = calls(dialer="legacy", campaign="legacy", agent="legacy", team="legacy", client="legacy")
    assert ids(response) == [1]
    assert response["items"][0]["user_group"] == "legacy"
    assert response["items"][0]["agent_name"] == "legacy"
    recording_db(2, campaign=None, dialer=None, agent=None)
    assert ids(calls(campaign="Unknown campaign", client="Unmapped Client", team="Unassigned")) == [2]


def test_filtering_precedes_pagination_and_counting(recording_db):
    for identifier in range(1, 7):
        recording_db(identifier, campaign="DEBT" if identifier % 2 else "idrdebt")
    response = calls(campaign="debt", limit=1, offset=1)
    assert ids(response) == [3]
    assert response["total"] == 3
    assert calls(campaign="debt", offset=3)["items"] == []


def test_group_uses_same_primary_recording_as_dropdowns_without_duplicates(recording_db):
    recording_db(1, {"team": "Primary", "campaign": "DEBT"}, campaign=None)
    recording_db(1, {"team": "Secondary", "campaign": "OTHER"}, campaign=None, record_id="segment-2")
    response = calls(campaign="DEBT", team="Primary")
    assert ids(response) == [1]
    assert response["total"] == 1
    assert response["items"][0]["campaign_id"] == "DEBT"
    assert response["items"][0]["user_group"] == "Primary"
    assert calls(team="Secondary")["total"] == 0


def test_combined_filters_preserve_status_dates_and_authoritative_search(recording_db, monkeypatch):
    recording_db(1, {"team": "T", "lead_id": "77"}, lead_id="77", raw_disposition="XFER")
    recording_db(2, {"team": "T", "lead_id": "77"}, lead_id="77", raw_disposition="XFERNA")
    recording_db(3, {"team": "T", "lead_id": "77"}, result="FAIL", lead_id="77", raw_disposition="XFER")
    monkeypatch.setattr(api, "_search_authoritative_vicidial", lambda *args: {("vicidial_blue", "77"): "***-***-1234"})
    response = calls(campaign="DEBT", team="T", result="PASS", date_from="2026-10-01",
                     date_to="2026-10-01", search="77")
    assert ids(response) == [1]
    assert response["total"] == 1
    assert response["items"][0]["lead_phone"] == "***-***-1234"
    assert calls(campaign="DEBT", date_from="2026-10-02")["total"] == 0
