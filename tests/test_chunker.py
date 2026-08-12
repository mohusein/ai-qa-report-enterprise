from pathlib import Path

from ingestion.Audio_Chunker import Audio_Chunker


def test_chunker_uses_ffmpeg_from_path(monkeypatch):
    monkeypatch.delenv("FFMPEG_BINARY", raising=False)
    monkeypatch.setattr("ingestion.Audio_Chunker.shutil.which", lambda _: "/usr/bin/ffmpeg")

    chunker = Audio_Chunker(chunk_minutes=5)

    assert chunker.ffmpeg_path == Path("/usr/bin/ffmpeg")


def test_chunker_honors_explicit_ffmpeg_path():
    chunker = Audio_Chunker(ffmpeg_path="/custom/ffmpeg")

    assert chunker.ffmpeg_path == Path("/custom/ffmpeg")
