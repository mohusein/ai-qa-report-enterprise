from pathlib import Path


def test_frontend_displays_api_final_result_without_score_recalculation():
    source = (Path(__file__).parents[1] / "frontend" / "src" / "App.tsx").read_text(
        encoding="utf-8"
    )
    frontend = Path(__file__).parents[1] / "frontend" / "src"
    for component in ("EvaluationBrowser.tsx", "ReportsWorkspace.tsx"):
        display = (frontend / component).read_text(encoding="utf-8")
        assert "call.final_result || call.overall_status" in display
        assert "qa_score > 50" not in display
        assert "qa_score <= 50" not in display
    assert "item.final_result || item.overall_status" in source
    assert "qa_score > 50" not in source
    assert "qa_score <= 50" not in source
    assert "non_gradable_reason_detail" in source
    assert "non_gradable_reason_code" in source
    assert "player.currentTime" in source
    assert "evidence.timestamp" in source
    assert "evidence.excerpt" in source
    assert "Array.isArray(criterion.evidence)" in source
    assert "segment.text || segment.content || segment.utterance" in source
    assert "segment.speaker_label || segment.speaker_role || segment.speaker_id" in source


def test_frontend_layout_keeps_content_clear_of_sidebar_and_formats_transcript_rows():
    styles = (Path(__file__).parents[1] / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    layout = (Path(__file__).parents[1] / "frontend" / "src" / "oct14-compatibility.css").read_text(encoding="utf-8")
    assert "grid-template-columns:260px minmax(0,1fr)" in layout
    assert ".timestamped-transcript" in styles
    assert ".transcript-row" in styles


def test_recording_details_renders_persisted_routing_contract():
    source = (Path(__file__).parents[1] / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    for field in (
        "raw_disposition", "canonical_disposition", "disposition_resolution_status",
        "calibration_selection_method", "calibration_selection_reason",
    ):
        assert f"item.{field}" in source


def test_anonymous_api_identity_opens_dashboard_without_login_redirect():
    source = (Path(__file__).parents[1] / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert 'setUser(x.username)' in source
    assert 'if (!user) return <Login' in source
    assert 'if (!user || !needsDashboard) return;' in source
    assert 'if (!user || !needsCalls) return;' in source
