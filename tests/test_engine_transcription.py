from pathlib import Path
from engine import QAEngine

"""
class: test_audio_transcription

purpose: tests the transcription 
engine for the QAEngine transcribing class

"""

#test path
def test_engine_transcribes_audio():
    audio_file = Path(
        r"C:\Users\jperk\PycharmProjects\ai-qa-report-enterprise\test_chunks\example.mp3"
    )

    engine = QAEngine()
    transcript = engine.transcribe_audio(audio_file)

    assert transcript
    assert isinstance(transcript, str)

    # print the results of the test
    print("\n======= ENGINE TRANSCRIPTION =========")
    print("\n====== TEST RESULTS: =========")
    print(transcript[:1000])