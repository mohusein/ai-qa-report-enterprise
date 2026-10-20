import transcription


def test_local_whisper_provider_is_selected(monkeypatch):
    monkeypatch.setattr(transcription.config, "LOCAL_WHISPER_MODEL", "small.en")
    provider = transcription._provider("local_whisper")
    assert provider.name == "local_whisper"
    assert provider.model == "small.en"


def test_local_whisper_real_audio(real_audio_path):
    result = transcription.LocalWhisperTranscriptionProvider().transcribe(str(real_audio_path))
    assert result.text.strip()
