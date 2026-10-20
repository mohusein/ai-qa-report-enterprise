import json

import pytest
from fastapi import HTTPException

import api.main as api


def call_search(**overrides):
    values = dict(
        q=None, search=None, search_type="auto", program=None, dialer=None,
        campaign=None, client=None, team=None, agent=None, payout_code=None,
        grade=None, review_status=None, raw_disposition=None,
        canonical_disposition=None, disposition_resolution_status=None,
        call_date=None, date_from=None, date_to=None, limit=25, offset=0,
    )
    values.update(overrides)
    return api.calls(**values)


def overview_search(**overrides):
    values = dict(
        dialer=None, campaign=None, client=None, team=None, agent=None,
        result=None, raw_disposition=None, canonical_disposition=None,
        disposition_resolution_status=None, date_from=None, date_to=None,
        q=None, search=None, search_type="auto",
    )
    values.update(overrides)
    return api.dashboard(**values)


def test_formatted_phone_is_normalized():
    assert api._normalize_recording_search("(602) 555-1234", "phone") == ("6025551234", "phone")
    assert api._normalize_recording_search("+1 602-555-1234", "phone") == ("6025551234", "phone")


def test_injection_input_is_rejected():
    with pytest.raises(HTTPException) as caught:
        api._normalize_recording_search("1' OR 1=1 --", "auto")
    assert caught.value.status_code == 422


def test_last_four_requires_explicit_permission(monkeypatch):
    monkeypatch.setattr(api, "ALLOW_LAST_FOUR_PHONE_SEARCH", False)
    with pytest.raises(HTTPException) as caught:
        api._normalize_recording_search("1234", "phone")
    assert caught.value.status_code == 403
    monkeypatch.setattr(api, "ALLOW_LAST_FOUR_PHONE_SEARCH", True)
    assert api._normalize_recording_search("1234", "phone") == ("1234", "phone")


def test_search_is_source_scoped_xfer_only_masked_and_filterable(monkeypatch):
    matches = {
        ("vicidial_red", "123"): "***-***-1212",
        ("vicidial_blue", "123"): "***-***-3434",
    }
    monkeypatch.setattr(api, "_search_authoritative_vicidial", lambda *args: matches)
    captured = []

    def rows(sql, params=()):
        captured.append((sql, params))
        if "SELECT DISTINCT" in sql:
            return [{
                "evaluation_id": 9, "call_uuid": "call-9", "call_group_id": "g-9",
                "agent_name": "Agent", "lead_phone": "6025551212", "call_date": "2026-08-26",
                "qa_score": 89, "overall_status": "PASS", "review_status": "pending",
                "call_timestamp": "2026-08-26T12:00:00", "source_dialer": "vicidial_red",
                "routed_campaign_id": "VA", "metadata_json": json.dumps({
                    "lead_id": "123", "source_dialer": "vicidial_red",
                    "campaign_id": "VA", "transfer_status": "XFER",
                }),
            }]
        if "COUNT(DISTINCT" in sql:
            return [{"total": 1}]
        return []

    monkeypatch.setattr(api, "fetch_rows", rows)
    monkeypatch.setattr(api, "_dashboard_rows", lambda: [{"evaluation_id": 9, "campaign": "VA"}])
    result = call_search(search="123", search_type="auto", campaign="VA")
    assert result["total"] == 1
    assert result["items"][0]["lead_id"] == "123"
    assert result["items"][0]["lead_phone"] == "***-***-1212"
    sql, params = next(item for item in captured if "SELECT DISTINCT" in item[0])
    assert "COALESCE(r.raw_disposition,'')" in sql
    assert "r.source=? AND r.lead_id=?" in sql
    assert ("vicidial_red", "123") == tuple(params[:2])
    assert "e.evaluation_id IN (9)" in sql


def test_empty_authoritative_match_returns_no_graded_rows(monkeypatch):
    monkeypatch.setattr(api, "_search_authoritative_vicidial", lambda *args: {})
    captured = []
    monkeypatch.setattr(
        api, "fetch_rows",
        lambda sql, params=(): captured.append((sql, params)) or ([{"total": 0}] if "COUNT" in sql else []),
    )
    result = call_search(search="999", search_type="lead_id")
    assert result["items"] == []
    assert any("1=0" in sql for sql, _ in captured)


def test_overview_search_is_source_scoped_and_updates_all_metrics(monkeypatch):
    rows = [
        {"evaluation_id": 1, "lead_id": "77", "source": "vicidial_red", "dialer": "vicidial_red",
         "campaign": "VA", "client": "A", "client_names": [], "team": "T", "agent": "One",
         "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED", "overall_status": "PASS",
         "qa_score": 89, "call_date": "2026-08-26", "call_timestamp": "2026-08-26T10:00:00", "calibration": "VA"},
        {"evaluation_id": 2, "lead_id": "77", "source": "vicidial_blue", "dialer": "vicidial_blue",
         "campaign": "DEBT", "client": "B", "client_names": [], "team": "T", "agent": "Two",
         "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED", "overall_status": "FAIL",
         "qa_score": 30, "call_date": "2026-08-26", "call_timestamp": "2026-08-26T11:00:00", "calibration": "DEBT"},
    ]
    monkeypatch.setattr(api, "_dashboard_rows", lambda: rows)
    monkeypatch.setattr(api, "_search_authoritative_vicidial", lambda *args: {("vicidial_red", "77"): "***-***-1212"})
    result = overview_search(search="77")
    assert result["summary"]["total"] == 1
    assert result["summary"]["pass_rate"] == 100
    assert result["by_dialer"] == [{"label": "vicidial_red", "count": 1}]
    assert result["by_disposition"] == [{"label": "TRANSFERRED", "count": 1}]


def test_overview_search_never_counts_non_xfer(monkeypatch):
    monkeypatch.setattr(api, "_dashboard_rows", lambda: [{
        "evaluation_id": 3, "lead_id": "88", "source": "vicidial_red", "dialer": "vicidial_red",
        "campaign": "VA", "client": "A", "client_names": [], "team": "T", "agent": "One",
        "raw_disposition": "XFERNA", "canonical_disposition": "TRANSFER_NO_PICKUP",
        "overall_status": "PASS", "qa_score": 89, "call_date": "2026-08-26",
        "call_timestamp": "2026-08-26T10:00:00", "calibration": "VA",
    }])
    monkeypatch.setattr(api, "_search_authoritative_vicidial", lambda *args: {("vicidial_red", "88"): "***"})
    assert overview_search(search="88")["summary"]["total"] == 0


def test_dashboard_analytics_use_filtered_real_evaluation_results(monkeypatch):
    rows = [{
        "evaluation_id": 1, "source": "vicidial_green", "dialer": "vicidial_green",
        "campaign": "MOR", "client": "Magnolia", "client_names": [], "team": "Sales",
        "agent": "Agent One", "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED",
        "disposition_resolution_status": "RESOLVED", "overall_status": "PASS", "qa_score": 80,
        "duration_seconds": 120, "recording_count": 2, "call_date": "2026-09-01",
        "call_timestamp": "2026-09-01T10:00:00", "calibration": "MAGNOLIA",
        "grading_json": json.dumps({"criteria": [
            {"criterion_id": "INTRO", "description": "Professional introduction", "status": "pass"},
            {"criterion_id": "DISCOVERY", "description": "Needs discovery", "status": "partial"},
        ]}),
    }, {
        "evaluation_id": 2, "source": "vicidial_green", "dialer": "vicidial_green",
        "campaign": "MOR", "client": "Magnolia", "client_names": [], "team": "Sales",
        "agent": "Agent Two", "raw_disposition": "XFER", "canonical_disposition": "TRANSFERRED",
        "disposition_resolution_status": "RESOLVED", "overall_status": "REVIEW_REQUIRED", "qa_score": 40,
        "duration_seconds": 60, "recording_count": 1, "call_date": "2026-09-01",
        "call_timestamp": "2026-09-01T11:00:00", "calibration": "MAGNOLIA",
        "grading_json": json.dumps({"criteria": [
            {"criterion_id": "INTRO", "description": "Professional introduction", "status": "fail"},
            {"criterion_id": "DISCOVERY", "description": "Needs discovery", "status": "pass"},
        ]}),
    }]
    monkeypatch.setattr(api, "_dashboard_rows", lambda: rows)
    result = overview_search(dialer="vicidial_green", campaign="MOR")
    assert result["summary"]["recordings_found"] == 3
    assert result["summary"]["average_audio_duration"] == 90
    assert result["summary"]["average_score"] == 60
    assert result["summary"]["review_rate"] == 50
    assert result["trends"] == [{
        "label": "2026-09-01", "count": 2, "average_score": 60.0,
        "pass_rate": 50.0, "review_rate": 50.0,
    }]
    assert [item["criterion_id"] for item in result["scorecard"]] == ["INTRO", "DISCOVERY"]
    assert result["scorecard"][0]["percent"] == 50
    assert result["scorecard"][1]["percent"] == 75

@pytest.mark.parametrize('selected,expected', [('PASS','PASS'),('FAIL','FAIL'),('REVIEW_REQUIRED','REVIEW_REQUIRED')])
def test_recordings_result_filter_uses_displayed_final_result(monkeypatch, selected, expected):
    import sqlite3
    connection = sqlite3.connect(':memory:')
    connection.execute('CREATE TABLE CallEvaluations (final_result TEXT, overall_status TEXT)')
    connection.executemany('INSERT INTO CallEvaluations VALUES (?,?)', [('PASS','FAIL'),('FAIL','PASS'),('REVIEW_REQUIRED','PASS'),(None,'PASS')])
    captured = []
    def rows(sql, params=()):
        captured.append((sql, params))
        return [{'total': 0}] if 'COUNT(DISTINCT' in sql else []
    monkeypatch.setattr(api, 'fetch_rows', rows)
    call_search(result=selected)
    sql, params = captured[0]
    predicate = sql.rsplit(' WHERE ', 1)[1].split(' ORDER BY ')[0]
    matches = connection.execute('SELECT final_result, overall_status FROM CallEvaluations e WHERE ' + predicate, params[:-2]).fetchall()
    assert matches
    assert all((final or original) == expected for final, original in matches)
    assert params[-3] == expected
    assert captured[1][1] == params[:-2]

