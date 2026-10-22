from fastapi.testclient import TestClient
from api import main


def test_coverage_ignores_dates_but_respects_scope(monkeypatch):
    rows = [dict(call_date=day, raw_disposition=raw, agent=agent, client="Client",
                 campaign="Campaign", dialer="Blue", team="Team", calibration="Test",
                 overall_status="PASS") for day, raw, agent in [
        ("2026-09-10", "XFER", "Alice"), ("2026-09-16", "XFER", "Alice"),
        ("2026-10-21", "XFER", "Bob"), ("2026-10-22", "NA", "Alice"),
        ("bad-date", "XFER", "Alice"), (None, "XFER", "Alice")]]
    monkeypatch.setattr(main, "_dashboard_rows", lambda: rows)
    monkeypatch.setattr(main, "_trend_summary", lambda rows: [])
    monkeypatch.setattr(main, "_scorecard_summary", lambda rows: [])
    monkeypatch.setattr(main, "_dialer_calibration_summary", lambda rows: [])
    main.app.dependency_overrides[main.require_dashboard_access] = lambda: None
    try:
        client = TestClient(main.app)
        response = client.get("/api/v1/dashboard", params=dict(agent="Alice", date_from="2026-10-16", date_to="2026-10-22"))
        assert response.status_code == 200
        data = response.json()
        assert data["summary"]["total"] == 0
        assert data["available_date_range"] == dict(date_from="2026-09-10", date_to="2026-09-16")
        recovered = client.get("/api/v1/dashboard", params=dict(agent="Alice", date_from="2026-09-10", date_to="2026-09-16")).json()
        assert recovered["summary"]["total"] == 2
        assert recovered["summary"]["pass_rate"] == 100
        assert recovered["available_date_range"] == data["available_date_range"]
        empty = client.get("/api/v1/dashboard", params=dict(agent="Nobody")).json()
        assert empty["available_date_range"] is None
    finally:
        main.app.dependency_overrides.pop(main.require_dashboard_access, None)
