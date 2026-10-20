from evidence_timestamps import format_timestamp, locate_excerpt, validate_criterion_evidence

SEGMENTS = [
    {"start": 40.2, "end": 44.8, "text": "Thank you for taking my call.", "speaker": "UNKNOWN", "ingestion_id": 7},
    {"start": 44.8, "end": 49.2, "text": "This call is being recorded for quality.", "speaker": "UNKNOWN", "ingestion_id": 7},
]

def test_real_segment_timestamp_and_unknown_speaker_are_preserved():
    evidence = locate_excerpt("This call is being recorded for quality.", SEGMENTS, 60)[0]
    assert evidence["start_seconds"] == 44.8
    assert evidence["end_seconds"] == 49.2
    assert evidence["timestamp"] == "00:44–00:49"
    assert evidence["speaker"] == "Unknown Speaker"
    assert evidence["ingestion_id"] == 7

def test_excerpt_can_span_multiple_real_segments():
    evidence = locate_excerpt("taking my call this call is being recorded", SEGMENTS, 60)[0]
    assert (evidence["start_seconds"], evidence["end_seconds"]) == (40.2, 49.2)

def test_fabricated_excerpt_is_rejected_to_review():
    result, error = validate_criterion_evidence(
        {"criterion_id": "disclosure", "status": "pass", "evidence": "invented quote"}, SEGMENTS, 60)
    assert error == "excerpt_mismatch"
    assert result["status"] == "review_required"
    assert result["evidence"] == []

def test_unverified_omission_requires_review_without_fake_timestamp():
    result, error = validate_criterion_evidence(
        {"criterion_id": "disclosure", "status": "fail", "evidence": "", "rationale": "Required statement was not found in the complete transcript."}, SEGMENTS, 60)
    assert error == "unverified_omission"
    assert result["status"] == "review_required"
    assert result["evidence_verified"] is False
    assert result["evidence_type"] == "ABSENCE"
    assert result["evidence"] == []

def test_timestamp_outside_audio_duration_is_rejected():
    assert locate_excerpt("being recorded", SEGMENTS, 45) == []

def test_timestamp_format_supports_hour_long_calls():
    assert format_timestamp(3661, 3667) == "01:01:01–01:01:07"
