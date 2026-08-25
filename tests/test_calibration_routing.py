import calibration_routing as routing


def test_each_active_dialer_selects_its_calibration():
    expected = {
        "vicidial_red": "VA",
        "vicidial_green": "MAGNOLIA",
        "vicidial_blue": "DEBT",
    }
    for dialer, calibration in expected.items():
        result = routing.select_calibration({"source_dialer": dialer})
        assert result["selected_calibration"] == calibration
        assert result["calibration_selection_method"] == "source_dialer"


def test_exact_dialer_campaign_route_has_highest_priority(monkeypatch):
    monkeypatch.setattr(routing, "DIALER_CALIBRATION_MAP", {"shared": "VA"})
    monkeypatch.setattr(
        routing, "CALIBRATION_ROUTES", {("shared", "campaign:debt-campaign"): "DEBT"}
    )
    result = routing.select_calibration({
        "source_dialer": "shared", "campaign_id": "DEBT-CAMPAIGN",
    })
    assert result["selected_calibration"] == "DEBT"
    assert result["calibration_selection_method"] == "source_dialer_plus_campaign"


def test_exact_dialer_list_route_is_supported(monkeypatch):
    monkeypatch.setattr(routing, "DIALER_CALIBRATION_MAP", {"shared": "VA"})
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {("shared", "list:42"): "MAGNOLIA"})
    result = routing.select_calibration({"source_dialer": "shared", "list_id": "42"})
    assert result["selected_calibration"] == "MAGNOLIA"
    assert result["calibration_selection_method"] == "source_dialer_plus_list"


def test_filename_metadata_detection_is_fallback(monkeypatch):
    monkeypatch.setattr(routing, "DIALER_CALIBRATION_MAP", {})
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({
        "source_dialer": "unmapped",
        "filename_loan_hint": "VA",
        "loan_hint_reliable": True,
    })
    assert result["selected_calibration"] == "VA"
    assert result["calibration_selection_method"].startswith("metadata_filename_fallback:")


def test_unmapped_dialer_requires_review(monkeypatch):
    monkeypatch.setattr(routing, "DIALER_CALIBRATION_MAP", {})
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({"source_dialer": "unmapped"}, "ambiguous call")
    assert result["selected_calibration"] is None
    assert result["calibration_selection_method"] == "unmapped_review_required"
    assert result["calibration_routing_error"]


def test_invalid_route_never_silently_uses_wrong_calibration(monkeypatch):
    monkeypatch.setattr(routing, "DIALER_CALIBRATION_MAP", {"broken": "NOT_A_PROFILE"})
    monkeypatch.setattr(routing, "CALIBRATION_ROUTES", {})
    result = routing.select_calibration({"source_dialer": "broken", "campaign_id": "VA"})
    assert result["selected_calibration"] is None
    assert result["calibration_selection_method"] == "routing_error"


def test_no_legacy_vendor_references_in_active_application_code():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    extensions = {".py", ".ts", ".tsx", ".yaml", ".yml", ".md"}
    excluded = {"tests", ".git", ".venv", "venv", "node_modules", "dist"}
    offenders = []
    forbidden = "y" + "tel"
    for path in root.rglob("*"):
        is_scanned = path.suffix.lower() in extensions or path.name.startswith(".env")
        if path.is_file() and is_scanned and not excluded.intersection(path.parts):
            if forbidden in path.read_text(encoding="utf-8", errors="ignore").casefold():
                offenders.append(str(path.relative_to(root)))
    assert offenders == []
