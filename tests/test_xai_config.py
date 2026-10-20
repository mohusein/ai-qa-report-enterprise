import runpy
from pathlib import Path


def test_xai_configuration_reads_environment_and_bounds_retries(monkeypatch):
    monkeypatch.setattr('dotenv.load_dotenv', lambda *a, **k: None)
    monkeypatch.setenv('XAI_API_KEY', 'unit-test-key')
    monkeypatch.setenv('XAI_STT_BASE_URL', 'https://example.invalid/v1/')
    monkeypatch.setenv('XAI_STT_FORMAT', 'false')
    monkeypatch.setenv('XAI_STT_MULTICHANNEL', 'true')
    monkeypatch.setenv('XAI_STT_TIMEOUT_SECONDS', '0')
    monkeypatch.setenv('XAI_STT_MAX_RETRIES', '999')
    config = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'config.py'))
    assert config['XAI_API_KEY'] == 'unit-test-key'
    assert config['XAI_STT_BASE_URL'] == 'https://example.invalid/v1'
    assert config['XAI_STT_FORMAT'] is False
    assert config['XAI_STT_MULTICHANNEL'] is True
    assert config['XAI_STT_TIMEOUT_SECONDS'] == 1
    assert config['XAI_STT_MAX_RETRIES'] == 5


def test_xai_without_key_fails_before_network_or_file_access(monkeypatch):
    import pytest
    import transcription
    monkeypatch.setattr(transcription.config, 'XAI_API_KEY', '')
    with pytest.raises(transcription.TranscriptionPermanentError, match='XAI_API_KEY is required'):
        transcription.XAITranscriptionProvider().transcribe('/nonexistent.mp3')
