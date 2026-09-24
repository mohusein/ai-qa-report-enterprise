import transcription


def test_turn_text_groups_adjacent_segments_by_speaker():
    segments = [
        transcription.TranscriptSegment("0", "Hello", 0, 1),
        transcription.TranscriptSegment("0", "there.", 1, 2),
        transcription.TranscriptSegment("1", "Hi.", 2, 3),
    ]
    assert transcription._turn_text(segments, "") == (
        "Speaker 0: Hello there.\nSpeaker 1: Hi."
    )


def test_configured_fallback_is_explicit(monkeypatch):
    class Broken:
        name = "openai"

        def transcribe(self, _):
            raise TimeoutError("temporary")

    class Working:
        name = "deepgram"

        def transcribe(self, _):
            return transcription.TranscriptionResult("ok", "deepgram", "test")

    monkeypatch.setattr(transcription.config, "TRANSCRIPTION_PROVIDER", "openai")
    monkeypatch.setattr(transcription.config, "TRANSCRIPTION_FALLBACK_PROVIDER", "deepgram")
    monkeypatch.setattr(transcription.config, "ENABLE_TRANSCRIPTION_FALLBACK", True)
    monkeypatch.setattr(
        transcription, "_provider",
        lambda name: Broken() if name == "openai" else Working(),
    )
    result = transcription.transcribe_audio("recording.mp3")
    assert result.text == "ok"
    assert result.fallback_used is True


def test_provider_failure_is_not_hidden_when_fallback_disabled(monkeypatch):
    class Broken:
        name = "openai"

        def transcribe(self, _):
            raise RuntimeError("provider failed")

    monkeypatch.setattr(transcription.config, "TRANSCRIPTION_PROVIDER", "openai")
    monkeypatch.setattr(transcription.config, "ENABLE_TRANSCRIPTION_FALLBACK", False)
    monkeypatch.setattr(transcription, "_provider", lambda _: Broken())
    try:
        transcription.transcribe_audio("recording.mp3")
    except RuntimeError as exc:
        assert "provider failed" in str(exc)
    else:
        raise AssertionError("Expected provider error")
