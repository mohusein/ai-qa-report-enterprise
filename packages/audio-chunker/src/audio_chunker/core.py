"""Split the first audio stream into isolated, ordered PCM WAV chunks."""
from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def _find_ffmpeg(explicit: str | Path | None) -> Path:
    configured = str(explicit) if explicit is not None else os.getenv("FFMPEG_BINARY", "")
    configured = configured.strip().strip('"')
    if configured:
        path = Path(os.path.expandvars(configured)).expanduser()
        if path.is_file():
            return path.resolve()
        discovered = shutil.which(str(path))
        if discovered:
            return Path(discovered)
        raise FileNotFoundError(f"Configured FFmpeg executable was not found: {configured}")
    discovered = shutil.which("ffmpeg")
    if discovered:
        return Path(discovered)
    raise FileNotFoundError("FFmpeg was not found. Install it on PATH or set FFMPEG_BINARY.")


class AudioChunker:
    """Create stereo, 16 kHz, signed 16-bit WAV chunks using FFmpeg.

    Each invocation creates its own directory inside output_dir. The caller
    owns successful outputs; failed runs remove only their own directory.
    """

    def __init__(
        self,
        chunk_minutes: float = 5,
        ffmpeg_path: str | Path | None = None,
    ) -> None:
        try:
            self.chunk_minutes = float(chunk_minutes)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("chunk_minutes must be a finite positive number") from exc
        if not math.isfinite(self.chunk_minutes) or self.chunk_minutes <= 0:
            raise ValueError("chunk_minutes must be a finite positive number")
        self.ffmpeg_path = _find_ffmpeg(ffmpeg_path)

    def chunk_file(self, audio_path: str | Path, output_dir: str | Path) -> list[Path]:
        """Return this run's chunk paths in playback order without editing source."""
        source = Path(audio_path).expanduser().resolve()
        if not source.is_file() or source.stat().st_size == 0:
            raise FileNotFoundError(f"Audio file is missing or empty: {source}")

        output_root = Path(output_dir).expanduser().resolve()
        output_root.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix="audio-chunks-", dir=output_root))
        command = [
            str(self.ffmpeg_path), "-nostdin", "-hide_banner", "-loglevel", "error",
            "-y", "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn",
            "-ac", "2", "-ar", "16000", "-c:a", "pcm_s16le",
            "-f", "segment", "-segment_time", str(self.chunk_minutes * 60),
            "-reset_timestamps", "1", "-segment_format", "wav",
            str(run_dir / "chunk_%06d.wav"),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
            chunks = sorted(
                run_dir.glob("chunk_*.wav"),
                key=lambda path: int(path.stem.rsplit("_", 1)[1]),
            )
            if not chunks or any(path.stat().st_size <= 44 for path in chunks):
                raise RuntimeError(f"FFmpeg created no usable audio chunks for {source}")
            return chunks
        except subprocess.CalledProcessError as exc:
            shutil.rmtree(run_dir, ignore_errors=True)
            detail = (exc.stderr or "FFmpeg returned a nonzero exit status").strip()[-2000:]
            raise RuntimeError(f"Audio chunking failed: {detail}") from exc
        except BaseException:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise
