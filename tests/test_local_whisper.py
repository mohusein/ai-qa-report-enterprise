import transcription


def test_local_whisper_provider_is_selected(monkeypatch):
    monkeypatch.setattr(transcription.config, "LOCAL_WHISPER_MODEL", "small.en")
    provider = transcription._provider("local_whisper")
    assert provider.name == "local_whisper"
    assert provider.model == "small.en"
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from transcription import LocalWhisperTranscriptionProvider

provider = LocalWhisperTranscriptionProvider()

result = provider.transcribe(
    #local file on my pc, as a test to transcribe the audio
    r"C:\Users\jperk\PycharmProjects\ai-qa-report-enterprise\tests\test_local_whisper\example.mp3"
)

print("======TEST RESULTS LOCAL WHISPER==========")
print("Provider:", result.provider)
print("Model:", result.model)
print("Language:", result.language)
print("Duration:", result.duration_seconds)
print("Transcript:")
print(result.text)
