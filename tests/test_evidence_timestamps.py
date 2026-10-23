from evidence_timestamps import format_timestamp, locate_excerpt, validate_criterion_evidence
import pytest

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

def test_omission_without_verified_applicability_requires_review():
    result, error = validate_criterion_evidence(
        {"criterion_id": "disclosure", "status": "fail", "evidence": "", "rationale": "Required statement was not found in the complete transcript."}, SEGMENTS, 60)
    assert error == "unverified_omission"
    assert result["status"] == "review_required"
    assert result["evidence_verified"] is False
    assert result["evidence"] == []

def test_timestamp_outside_audio_duration_is_rejected():
    assert locate_excerpt("being recorded", SEGMENTS, 45) == []

def test_timestamp_format_supports_hour_long_calls():
    assert format_timestamp(3661, 3667) == "01:01:01–01:01:07"


@pytest.mark.parametrize('apostrophe', ['\u2018', '\u2019', '\u02bc', '\uff07'])
def test_typographic_apostrophes_preserve_exact_contraction_and_source_bounds(apostrophe):
    source_text = f"I{apostrophe}m calling on a recorded line."
    source = [dict(text=source_text, start=3, end=7, speaker_role='agent')]
    result, error = validate_criterion_evidence(
        dict(status='pass', evidence="I'm calling on a recorded line."), source, 10)
    assert error is None and result['evidence_verified']
    assert result['timestamp_verified'] is True
    assert result['evidence'][0]['start_seconds'] == 3
    assert source[0]['text'] == source_text


def test_apostrophe_normalization_keeps_negation_and_duplicate_ambiguity():
    source = [dict(text="I don\u2019t have another loan.", start=1, end=3)]
    assert locate_excerpt("I don't have another loan.", source, 10)
    assert not locate_excerpt('I do have another loan.', source, 10)
    source.append(dict(text="I don't have another loan.", start=4, end=6))
    result, error = validate_criterion_evidence(
        dict(status='pass', evidence="I don't have another loan."), source, 10)
    assert error == 'excerpt_mismatch' and not result['evidence_verified']
