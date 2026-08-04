""""

    -test_real_transcription -

test file for the audio chunker

    
"""""


from transcription import transcribe_audio

result = transcribe_audio(

    r"C:\Users\jperk\PycharmProjects\ai-qa-report-enterprise\test_chunks\example.mp3"
)

print("\n===== TRANSCRIPTION COMPLETE =====")
print("Provider:", result.provider)
print("Model:", result.model)
print("Duration:", result.duration_seconds)
print("Characters:", len(result.text))
print("\n===== TRANSCRIPT =====")
print(result.text)