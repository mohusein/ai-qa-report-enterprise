"""Command-line entry point: print an ordered JSON list of chunk paths."""
import argparse
import json
import sys

from . import AudioChunker


def main() -> int:
    parser = argparse.ArgumentParser(description="Split audio into stereo 16 kHz PCM WAV chunks.")
    parser.add_argument("audio_path", help="Input audio file supported by your FFmpeg build")
    parser.add_argument("output_dir", help="Parent directory for this run's isolated chunk folder")
    parser.add_argument("--chunk-minutes", type=float, default=5, help="Target duration (default: 5)")
    parser.add_argument("--ffmpeg", help="FFmpeg executable; overrides FFMPEG_BINARY and PATH")
    args = parser.parse_args()
    try:
        chunks = AudioChunker(args.chunk_minutes, args.ffmpeg).chunk_file(args.audio_path, args.output_dir)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"audio-chunker: {exc}", file=sys.stderr)
        return 1
    print(json.dumps([str(path) for path in chunks]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
