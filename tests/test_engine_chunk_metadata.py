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

def test_combination_preserves_provider_speaker_roles_and_word_evidence():
    source = TranscriptSegment('SPEAKER_00', 'Hello', 1, 3,
        speaker_id='SPEAKER_00', speaker_role='agent', speaker_label='Agent',
        words=[{'word': 'Hello', 'start': 1, 'end': 2, 'confidence': .95}])
    result = combine_transcription_results([TranscriptionResult('Hello', 'whisper_api', 'diarized', [source], duration_seconds=4)])
    row = result.segments_as_dicts()[0]
    assert row['speaker_id'] == 'SPEAKER_00'
    assert row['speaker_role'] == 'agent'
    assert row['speaker_label'] == 'Agent'
    assert row['words'] == source.words


def test_independent_chunk_identities_do_not_merge_and_word_offsets_follow_segments():
    first = TranscriptSegment('SPEAKER_00', 'Hello', 1, 2, speaker_id='SPEAKER_00', speaker_role='agent')
    second = TranscriptSegment('SPEAKER_00', 'Yes', 1, 2, speaker_id='SPEAKER_00', speaker_role='homeowner',
        words=[{'word': 'Yes', 'start': 1, 'end': 2}])
    results = [TranscriptionResult('Hello', 'whisper_api', 'diarized', [first], duration_seconds=300),
        TranscriptionResult('Yes', 'whisper_api', 'diarized', [second], duration_seconds=3)]
    combined = combine_transcription_results(results)
    assert combined.segments[0].speaker_id != combined.segments[1].speaker_id
    assert [s.speaker_role for s in combined.segments] == ['agent', 'homeowner']
    assert combined.segments[1].words[0]['start'] == 301
    assert combined.segments[1].words[0]['end'] == 302
    assert second.words[0]['start'] == 1


def test_unknown_speakers_are_never_promoted_to_agent_from_text():
    from transcript_segments import canonicalize_segments
    source = TranscriptSegment('UNKNOWN', 'This is Jane on a recorded line.', 0, 2)
    result = combine_transcription_results([TranscriptionResult(source.text, 'local_whisper', 'small.en', [source])])
    row = canonicalize_segments(result.segments_as_dicts())[0]
    assert row['speaker_role'] == 'unknown'
    assert row['speaker_id'] == ''
