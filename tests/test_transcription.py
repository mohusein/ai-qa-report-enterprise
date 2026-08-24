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

        def transcribe(self, _, prompt=None):
            raise TimeoutError("temporary")

    class Working:
        name = "deepgram"

        def transcribe(self, _, prompt=None):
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

        def transcribe(self, _, prompt=None):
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


def test_prompt_contains_sanitized_deduplicated_trusted_names(monkeypatch):
    monkeypatch.setattr(transcription.config, "WHISPER_MAX_HINT_CHARS", 800)
    prompt = transcription.build_transcription_prompt({
        "metadata_agent_name": "  Amina\x00 Hassan <admin> ",
        "agent_username": "ahassan",
        "lead_first_name": "Siobhan",
        "lead_last_name": "Nguyen",
        "client_names": ["Say Go", "say go"],
    })
    assert "Amina Hassan admin" in prompt
    assert "ahassan" in prompt and "Siobhan" in prompt and "Nguyen" in prompt
    assert prompt.casefold().count("say go") == 1
    assert "\x00" not in prompt and "<" not in prompt


def test_prompt_length_is_bounded(monkeypatch):
    monkeypatch.setattr(transcription.config, "WHISPER_MAX_HINT_CHARS", 120)
    assert len(transcription.build_transcription_prompt({"agent_name": "x" * 500})) <= 120


def test_prompt_excludes_contact_data():
    prompt = transcription.build_transcription_prompt({
        "agent_name": "agent@example.com", "customer_name": "+1 (602) 555-0199"
    })
    assert "@" not in prompt and "555" not in prompt


def test_local_whisper_receives_decoding_configuration(monkeypatch):
    calls = []
    class Model:
        def transcribe(self, path, **kwargs):
            calls.append(kwargs)
            return [], type("Info", (), {"duration": 0, "language": "en"})()
    provider = transcription.LocalWhisperTranscriptionProvider("small.en")
    monkeypatch.setattr(provider, "_load_model", lambda: Model())
    monkeypatch.setattr(transcription.config, "WHISPER_BEAM_SIZE", 7)
    monkeypatch.setattr(transcription.config, "WHISPER_VAD_MIN_SILENCE_MS", 650)
    provider.transcribe("call.mp3", prompt="Expected spelling: Siobhan")
    assert calls[0]["beam_size"] == 7
    assert calls[0]["vad_parameters"] == {"min_silence_duration_ms": 650}
    assert calls[0]["initial_prompt"] == "Expected spelling: Siobhan"
