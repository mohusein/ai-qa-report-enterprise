""""
  -  Audio chunker -

  purpose:
  needed to split up the mp3 audio files,
  since the AI can only accept files over 100 to 500 MB

  """

from pathlib import Path
import subprocess


class Audio_Chunker:

    #constructor
    def __init__(self, chunk_minutes=5):   # chunk audio down to 5 minutes
        self.chunk_minutes = chunk_minutes

        #ffmpeg inside of the project
        project_root = Path(__file__).resolve().parent.parent
        self.ffmpeg_path = project_root /"ffmpeg" / "bin" / "ffmpeg.exe"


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
            #capture_output=True,
            text=True,
        )

        return sorted(
            output_dir.glob(f"{audio_path.stem}_chunk_*.mp3")
        )
