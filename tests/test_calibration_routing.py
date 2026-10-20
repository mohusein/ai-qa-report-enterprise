import calibration_routing as routing


def test_each_active_dialer_requires_verified_campaign():
    expected = {
        "vicidial_red": "VA",
        "vicidial_green": "MAGNOLIA",
        "vicidial_blue": "DEBT",
    }
    campaigns = {"vicidial_red": "VA", "vicidial_green": "MOR", "vicidial_blue": "DEBT"}
    for dialer, calibration in expected.items():
        result = routing.select_calibration({"source_dialer": dialer, "campaign_id": campaigns[dialer]})
        assert result["selected_calibration"] == calibration
        assert result["calibration_selection_method"] == "DIALER_CAMPAIGN"


def test_five_green_source_aliases_and_identifier_normalization_resolve_magnolia():
    calls = [
        {"source_dialer": "green", "campaign_id": " MOR ", "list_id": 26081706},
        {"source_dialer": "GREEN", "campaign_id": "mor", "list_id": "26081707"},
        {"source_dialer": "vicidial_green", "campaign_id": "MOR", "list_id": "202605151"},
        {"source_dialer": "configured_vicidial_green", "campaign_id": "MOR", "list_id": "2026051456"},
        {"source": "green", "campaign_id": "MOR", "list_id": "202608073"},
    ]
    for metadata in calls:
        result = routing.select_calibration(metadata)
        assert result["source_dialer"] == "vicidial_green"
        assert result["selected_calibration"] == "MAGNOLIA"
        assert result["resolved_client"] == "Magnolia Bank"
        assert result["script_resolution_status"] == "resolved"


def test_overlapping_list_routes_remain_dialer_scoped(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {
        ("vicidial_green", "list:42"): "MAGNOLIA",
        ("vicidial_blue", "list:42"): "DEBT",
    })
    assert routing.select_calibration({"source": "green", "list_id": 42})["selected_calibration"] == "MAGNOLIA"
    assert routing.select_calibration({"source": "blue", "list_id": "42"})["selected_calibration"] == "DEBT"


def test_missing_authoritative_metadata_stays_pending_not_unknown(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({"source_dialer": "green"})
    assert result["selected_calibration"] is None
    assert result["calibration_selection_method"] == "PENDING_METADATA"
    assert result["script_resolution_status"] == "pending_script_resolution"


def test_verified_but_unmapped_metadata_is_unknown(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({
        "source_dialer": "green", "campaign_id": "NOT_CONFIGURED",
        "metadata_sync_complete": True,
    })
    assert result["calibration_selection_method"] == "UNMAPPED"
    assert result["script_resolution_status"] == "unknown_script"


def test_exact_dialer_campaign_route_has_highest_priority(monkeypatch):
    monkeypatch.setattr(
        routing, "CALIBRATION_ROUTES", {("shared", "campaign:debt-campaign"): "DEBT"}
    )
    result = routing.select_calibration({
        "source_dialer": "shared", "campaign_id": "DEBT-CAMPAIGN",
    })
    assert result["selected_calibration"] == "DEBT"
    assert result["calibration_selection_method"] == "DIALER_CAMPAIGN"


def test_exact_dialer_list_route_is_supported(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {("shared", "list:42"): "MAGNOLIA"})
    result = routing.select_calibration({"source_dialer": "shared", "list_id": "42"})
    assert result["selected_calibration"] == "MAGNOLIA"
    assert result["calibration_selection_method"] == "DIALER_LIST"


def test_filename_metadata_detection_is_fallback(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({
        "source_dialer": "unmapped",
        "filename_loan_hint": "VA",
        "loan_hint_reliable": True,
    })
    assert result["selected_calibration"] == "VA"
    assert result["calibration_selection_method"] == "FILENAME_HINT"


def test_missing_dialer_metadata_remains_pending(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({"source_dialer": "unmapped"}, "ambiguous call")
    assert result["selected_calibration"] is None
    assert result["calibration_selection_method"] == "PENDING_METADATA"
    assert result["calibration_routing_error"]


def test_invalid_route_never_silently_uses_wrong_calibration(monkeypatch):
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {("broken", "campaign:va"): "NOT_A_PROFILE"})
    result = routing.select_calibration({"source_dialer": "broken", "campaign_id": "VA"})
    assert result["selected_calibration"] is None
    assert result["calibration_selection_method"] == "UNMAPPED"


def test_no_legacy_vendor_references_in_active_application_code():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    extensions = {".py", ".ts", ".tsx", ".yaml", ".yml", ".md"}
    excluded = {"tests", ".git", ".venv", "venv", "node_modules", "dist", "artifacts"}
    offenders = []
    forbidden = "y" + "tel"
    import os
    for directory, directories, filenames in os.walk(root):
        directories[:] = [name for name in directories if name not in excluded
                          and (not name.startswith(".") or name == ".github")]
        for name in filenames:
            path = Path(directory) / name
            is_scanned = path.suffix.lower() in extensions or name in {".env.example", ".env.docker.example"}
            if is_scanned and forbidden in path.read_text(encoding="utf-8", errors="ignore").casefold():
                offenders.append(str(path.relative_to(root)))
    assert offenders == []
