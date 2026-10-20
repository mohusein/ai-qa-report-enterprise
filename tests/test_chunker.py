from pathlib import Path

from ingestion.Audio_Chunker import Audio_Chunker


def test_chunker_uses_ffmpeg_from_path(monkeypatch):
    monkeypatch.delenv("FFMPEG_BINARY", raising=False)
    monkeypatch.setattr("ingestion.Audio_Chunker.shutil.which", lambda _: "/usr/bin/ffmpeg")

    chunker = Audio_Chunker(chunk_minutes=5)

    assert chunker.ffmpeg_path == Path("/usr/bin/ffmpeg")


def test_chunker_honors_explicit_ffmpeg_path(tmp_path):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"mock executable")
    chunker = Audio_Chunker(ffmpeg_path=str(executable))
    assert chunker.ffmpeg_path == executable


def test_chunker_rejects_missing_explicit_ffmpeg_path(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        Audio_Chunker(ffmpeg_path=str(tmp_path / "missing-ffmpeg"))
