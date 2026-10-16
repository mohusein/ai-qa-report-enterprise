"""Opt-in audio test for the complete engine transcription path."""
from engine import QAEngine


def test_engine_transcribes_audio(real_audio_path):
    transcript = QAEngine().transcribe_audio(str(real_audio_path))
    assert isinstance(transcript, str)
    assert transcript.strip()
