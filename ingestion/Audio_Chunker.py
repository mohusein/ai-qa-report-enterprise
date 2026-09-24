"""Split audio into provider-sized chunks with the local FFmpeg executable."""

import os
from pathlib import Path
import shutil
import subprocess


class Audio_Chunker:

    def __init__(self, chunk_minutes=5, ffmpeg_path=None):
        self.chunk_minutes = chunk_minutes

        configured = ffmpeg_path or os.getenv("FFMPEG_BINARY")
        bundled = (
            Path(__file__).resolve().parent.parent
            / "ffmpeg"
            / "bin"
            / "ffmpeg.exe"
        )
        discovered = shutil.which("ffmpeg")

        if configured:
            self.ffmpeg_path = Path(configured)
        elif discovered:
            self.ffmpeg_path = Path(discovered)
        elif bundled.is_file():
            self.ffmpeg_path = bundled
        else:
            raise FileNotFoundError(
                "FFmpeg was not found. Install ffmpeg or set FFMPEG_BINARY."
            )

    def chunk_file(self, audio_path, output_dir):
        """
        Split an audio file into smaller chunks.

        Returns:
            list[Path]: Paths to the generated audio chunks.
        """

        audio_path = Path(audio_path)
        output_dir = Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)

        output_pattern = output_dir / f"{audio_path.stem}_chunk_%03d.mp3"

        chunk_seconds = self.chunk_minutes * 60

        command = [
            str(self.ffmpeg_path),
            "-i",
            str(audio_path),
            "-f",
            "segment",
            "-segment_time",
            str(chunk_seconds),
            "-c",
            "copy",
            str(output_pattern),
        ]

        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )

        return sorted(
            output_dir.glob(f"{audio_path.stem}_chunk_*.mp3")
        )
