"""Opt-in end-to-end test using the configured transcription provider."""
from transcription import transcribe_audio


def test_real_transcription(real_audio_path):
    result = transcribe_audio(str(real_audio_path))
    assert result.text.strip()
