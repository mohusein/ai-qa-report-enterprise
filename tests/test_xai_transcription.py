import httpx
import pytest

import transcription


def _configure(monkeypatch, retries=0):
    monkeypatch.setattr(transcription.config, "XAI_API_KEY", "test-key-never-logged")
    monkeypatch.setattr(transcription.config, "XAI_STT_BASE_URL", "https://api.x.ai/v1")
    monkeypatch.setattr(transcription.config, "XAI_STT_LANGUAGE", "en")
    monkeypatch.setattr(transcription.config, "XAI_STT_FORMAT", True)
    monkeypatch.setattr(transcription.config, "XAI_STT_MULTICHANNEL", False)
    monkeypatch.setattr(transcription.config, "XAI_STT_TIMEOUT_SECONDS", 30)
    monkeypatch.setattr(transcription.config, "XAI_STT_MAX_RETRIES", retries)
    monkeypatch.setattr(transcription.time, "sleep", lambda _: None)


def _audio(tmp_path, suffix=".mp3"):
    path = tmp_path / f"recording{suffix}"
    path.write_bytes(b"safe mocked audio")
    return path


def _response(status=200, payload=None, headers=None):
    request = httpx.Request("POST", "https://api.x.ai/v1/stt")
    return httpx.Response(status, json=payload or {}, headers=headers, request=request)


def test_xai_success_and_timestamp_normalization(tmp_path, monkeypatch):
    _configure(monkeypatch)
    observed = {}

    def post(url, **kwargs):
        observed.update(url=url, **kwargs)
        return _response(200, {
            "text": "Hello world.", "language": "en", "duration": 1.26,
            "words": [
                {"text": "Hello", "start": 0, "end": 0.5, "confidence": .98},
                {"text": "world.", "start": .55, "end": 1.26},
            ],
        }, {"x-request-id": "req-redacted", "x-zero-data-retention": "true"})

    monkeypatch.setattr(httpx, "post", post)
    result = transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path)))
    assert result.text == "Hello world."
    assert result.provider == "xai"
    assert result.language == "en"
    assert result.duration_seconds == 1
    assert [(item.start, item.end, item.text) for item in result.segments] == [
        (0.0, 0.5, "Hello"), (.55, 1.26, "world.")
    ]
    assert result.request_id == "req-redacted"
    assert result.zero_data_retention is True
    assert observed["data"] == {"format": "true", "language": "en", "multichannel": "false"}
    assert observed["files"]["file"][0].endswith(".mp3")
    assert observed["headers"]["Authorization"].startswith("Bearer ")


@pytest.mark.parametrize("status", [400, 401, 403, 413])
def test_xai_permanent_http_errors_are_not_retried(tmp_path, monkeypatch, status):
    _configure(monkeypatch, retries=3)
    calls = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(1) or _response(status))
    with pytest.raises(transcription.TranscriptionPermanentError):
        transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path, ".wav")))
    assert len(calls) == 1


@pytest.mark.parametrize("status", [429, 500, 503])
def test_xai_transient_http_errors_use_bounded_retries(tmp_path, monkeypatch, status):
    _configure(monkeypatch, retries=2)
    calls = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(1) or _response(
        status, headers={"Retry-After": "0"}
    ))
    with pytest.raises(transcription.TranscriptionRetryableError):
        transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path)))
    assert len(calls) == 3


def test_xai_timeout_is_retryable(tmp_path, monkeypatch):
    _configure(monkeypatch, retries=1)
    calls = []
    request = httpx.Request("POST", "https://api.x.ai/v1/stt")
    def timeout(*args, **kwargs):
        calls.append(1)
        raise httpx.ReadTimeout("timeout", request=request)
    monkeypatch.setattr(httpx, "post", timeout)
    with pytest.raises(transcription.TranscriptionRetryableError):
        transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path)))
    assert len(calls) == 2


def test_xai_malformed_response_is_permanent(tmp_path, monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _response(200, {"text": "missing fields"}))
    with pytest.raises(transcription.TranscriptionPermanentError):
        transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path)))


def test_xai_rejects_unsupported_file_without_api_call(tmp_path, monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("must not call API"))
    with pytest.raises(transcription.TranscriptionPermanentError):
        transcription.XAITranscriptionProvider().transcribe(str(_audio(tmp_path, ".m4a")))
