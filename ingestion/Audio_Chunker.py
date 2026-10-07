"""Create isolated audio chunks with the application's FFmpeg executable."""
from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from audio_validation import _ffmpeg_binary


class Audio_Chunker:
    """Keep the existing engine interface while producing compatible WAV files."""

    def __init__(
        self,
        chunk_minutes: float = 5,
        ffmpeg_path: str | Path | None = None,
    ) -> None:
        try:
            self.chunk_minutes: float = float(chunk_minutes)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("chunk_minutes must be a finite positive number") from exc
        if not math.isfinite(self.chunk_minutes) or self.chunk_minutes <= 0:
            raise ValueError("chunk_minutes must be a finite positive number")

        if ffmpeg_path is None:
            self.ffmpeg_path: Path = Path(_ffmpeg_binary("ffmpeg"))
        else:
            configured: Path = Path(os.path.expandvars(str(ffmpeg_path))).expanduser()
            discovered: str | None = shutil.which(str(configured))
            if configured.is_file():
                self.ffmpeg_path = configured.resolve()
            elif discovered:
                self.ffmpeg_path = Path(discovered)
            else:
                raise FileNotFoundError(f"Configured FFmpeg executable was not found: {ffmpeg_path}")

    def chunk_file(
        self,
        audio_path: str | Path,
        output_dir: str | Path,
    ) -> list[Path]:
        """Return only this run's chunks; callers own their cleanup after use."""
        source: Path = Path(audio_path).expanduser().resolve()
        if not source.is_file() or source.stat().st_size == 0:
            raise FileNotFoundError(f"Audio file is missing or empty: {source}")

        output_root: Path = Path(output_dir).expanduser().resolve()
        output_root.mkdir(parents=True, exist_ok=True)
        # Concurrent calls and retries must never reuse another run's chunks.
        run_dir: Path = Path(tempfile.mkdtemp(prefix="qa-chunks-", dir=output_root))
        output_pattern: Path = run_dir / "chunk_%06d.wav"
        chunk_seconds: float = self.chunk_minutes * 60

        command: list[str] = [
            str(self.ffmpeg_path), "-nostdin", "-hide_banner", "-loglevel", "error",
            "-y", "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn",
            "-ac", "2", "-ar", "16000", "-c:a", "pcm_s16le",               # chunk into stereo sound, 2 channel
            "-f", "segment", "-segment_time", str(chunk_seconds),
            "-reset_timestamps", "1", "-segment_format", "wav",
            str(output_pattern),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
            chunks: list[Path] = sorted(
                run_dir.glob("chunk_*.wav"),
                key=lambda path: int(path.stem.rsplit("_", 1)[1]),
            )
            if not chunks or any(path.stat().st_size <= 44 for path in chunks):
                raise RuntimeError(f"FFmpeg created no usable audio chunks for {source}")
            return chunks
        except subprocess.CalledProcessError as exc:
            shutil.rmtree(run_dir, ignore_errors=True)
            detail: str = (exc.stderr or "FFmpeg returned a nonzero exit status").strip()[-2000:]
            raise RuntimeError(f"Audio chunking failed: {detail}") from exc
        except Exception:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise
