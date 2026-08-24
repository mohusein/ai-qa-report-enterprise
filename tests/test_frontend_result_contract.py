from pathlib import Path


def test_frontend_displays_api_final_result_without_score_recalculation():
    source = (Path(__file__).parents[1] / "frontend" / "src" / "App.tsx").read_text(
        encoding="utf-8"
    )
    assert "call.final_result || call.overall_status" in source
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
    assert "grid-template-columns: 315px minmax(0, 1fr)" in styles
    assert ".timestamped-transcript" in styles
    assert ".transcript-row" in styles
