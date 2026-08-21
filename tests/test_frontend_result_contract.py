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
