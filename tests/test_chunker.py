from ingestion.Audio_Chunker import Audio_Chunker

chunker = Audio_Chunker(chunk_minutes=5)

chunks = chunker.chunk_file(
    r"C:\Users\jperk\PycharmProjects\ai-qa-report-enterprise\test_chunks\example.mp3",
    r".\test_chunks"
)

print("Chunks created:")

for chunk in chunks:
    print(chunk)