from types import SimpleNamespace

from fastapi.testclient import TestClient

import whisper_service.app as service


class FakeModel:
    def transcribe(self, path, **kwargs):
        segment = SimpleNamespace(
            start=0.0, end=1.5, text=" Hello world.", avg_logprob=-0.1,
            no_speech_prob=0.01,
        )
        return iter([segment]), SimpleNamespace(language="en", duration=1.5)


def test_service_requires_api_key_and_returns_structured_result(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "API_KEY", "test-secret")
    monkeypatch.setattr(service, "TEMP_DIR", str(tmp_path))
    monkeypatch.setattr(service, "_model", FakeModel())
    with TestClient(service.app) as client:
        assert client.get("/health").status_code == 401
        health = client.get("/health", headers={"X-API-Key": "test-secret"})
        assert health.status_code == 200
        response = client.post(
            "/v1/transcriptions",
            headers={"X-API-Key": "test-secret", "X-Recording-ID": "recording-123"},
            files={"audio": ("call.wav", b"fake-audio", "audio/wav")},
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["recording_id"] == "recording-123"
    assert payload["processing_status"] == "completed"
    assert payload["transcript"] == "Hello world."
    assert payload["timestamps"][0]["start"] == 0.0
    assert payload["timestamps"][0]["confidence"] > 0.8
    assert list(tmp_path.iterdir()) == []
