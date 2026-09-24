""""

    -test_real_transcription -

test file for the audio chunker

    
"""""
from engine import QAEngine
from transcription import transcribe_audio

def test_real_transcription():
    engine = QAEngine()

result = transcribe_audio(

    r"C:\Users\jperk\PycharmProjects\ai-qa-report-enterprise\test_chunks\example.mp3"
)

print("\n===== TRANSCRIPTION COMPLETE =====")
print("Characters:", len(result.text))
print("\n===== TRANSCRIPT =====")
print(result.text)

assert result.text