from engine import combine_transcription_results
from transcription import TranscriptSegment, TranscriptionResult


def test_combined_chunk_result_preserves_model_and_offsets_segments():
    results = [
        TranscriptionResult("first", "openai", "gpt-4o-transcribe-diarize", [TranscriptSegment("A", "first", 1, 3)], "en", 300),
        TranscriptionResult("second", "openai", "gpt-4o-transcribe-diarize", [TranscriptSegment("B", "second", 2, 5)], "en", 120),
    ]

    combined = combine_transcription_results(results)

    assert combined.text == "first\n\nsecond"
    assert combined.provider == "openai"
    assert combined.model == "gpt-4o-transcribe-diarize"
    assert combined.duration_seconds == 420
    assert combined.segments[1].start == 302
    assert combined.segments[1].end == 305
