"""Unit and real-FFmpeg contract tests, using synthetic audio only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

from audio_chunker import AudioChunker, Audio_Chunker


class ChunkerTests(unittest.TestCase):
    def test_invalid_durations(self):
        for value in (0, -1, "bad", None, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                AudioChunker(value)

    def test_legacy_name(self):
        self.assertIs(Audio_Chunker, AudioChunker)

    def test_path_discovery(self):
        with patch.dict(os.environ, {"FFMPEG_BINARY": ""}), patch(
            "audio_chunker.core.shutil.which", return_value="/tools/ffmpeg"
        ):
            self.assertEqual(AudioChunker().ffmpeg_path, Path("/tools/ffmpeg"))

    def test_environment_and_explicit_precedence(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / "ffmpeg"
            executable.touch()
            with patch.dict(os.environ, {"FFMPEG_BINARY": str(executable)}):
                self.assertEqual(AudioChunker().ffmpeg_path, executable.resolve())
            with patch.dict(os.environ, {"FFMPEG_BINARY": "/missing/executable"}):
                self.assertEqual(AudioChunker(ffmpeg_path=executable).ffmpeg_path, executable.resolve())

    def test_missing_executable(self):
        with patch.dict(os.environ, {"FFMPEG_BINARY": ""}), patch(
            "audio_chunker.core.shutil.which", return_value=None
        ), self.assertRaises(FileNotFoundError):
            AudioChunker()

    def test_missing_configured_executable_does_not_silently_fall_back(self):
        with patch.dict(os.environ, {"FFMPEG_BINARY": "/missing/executable"}), patch(
            "audio_chunker.core.shutil.which", return_value=None
        ), self.assertRaises(FileNotFoundError):
            AudioChunker()

    def test_missing_and_empty_inputs_do_not_create_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / "ffmpeg"
            executable.touch()
            chunker = AudioChunker(ffmpeg_path=executable)
            for source in (root / "missing.wav", executable):
                with self.assertRaises(FileNotFoundError):
                    chunker.chunk_file(source, root / "out")
            self.assertFalse((root / "out").exists())

    def test_unusable_output_is_cleaned_up(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input.wav"
            source.write_bytes(b"placeholder")
            chunker = AudioChunker(ffmpeg_path=source)
            output = root / "out"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_text("keep")
            with patch("audio_chunker.core.subprocess.run"), self.assertRaises(RuntimeError):
                chunker.chunk_file(source, output)
            self.assertEqual(list(output.iterdir()), [sentinel])


FFMPEG = os.getenv("FFMPEG_BINARY") or shutil.which("ffmpeg")


@unittest.skipUnless(FFMPEG, "FFmpeg is required for synthetic audio integration tests")
class AudioIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "synthetic stereo input.wav"
        # Distinct channels and per-second levels make ordering observable.
        frames = b"".join(
            struct.pack("<hh", 1000 * (1 + index // 32000), -2000)
            for index in range(80000)
        )
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((2, 2, 32000, 0, "NONE", "not compressed"))
            audio.writeframes(frames)
        self.chunker = AudioChunker(chunk_minutes=1 / 60, ffmpeg_path=FFMPEG)

    def test_format_duration_order_channels_and_source_preservation(self):
        before = hashlib.sha256(self.source.read_bytes()).digest()
        chunks = self.chunker.chunk_file(self.source, self.root / "output with spaces")
        self.assertEqual(len(chunks), 3)
        self.assertEqual([p.name for p in chunks], [f"chunk_{i:06d}.wav" for i in range(3)])
        total_frames = 0
        levels = []
        for path in chunks:
            self.assertTrue(path.is_absolute())
            with wave.open(str(path), "rb") as audio:
                self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (2, 2, 16000))
                total_frames += audio.getnframes()
                self.assertLessEqual(audio.getnframes() / 16000, 1.13)
                audio.setpos(min(3200, audio.getnframes() - 1))
                left, right = struct.unpack("<hh", audio.readframes(1))
                levels.append(left)
                self.assertAlmostEqual(right, -2000, delta=5)
        self.assertEqual(levels, [1000, 2000, 3000])
        self.assertAlmostEqual(total_frames / 16000, 2.5, delta=0.001)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).digest(), before)

    def test_short_mono_input(self):
        source = self.root / "mono.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(struct.pack("<h", 1000) * 4000)
        chunks = self.chunker.chunk_file(source, self.root / "out")
        self.assertEqual(len(chunks), 1)
        with wave.open(str(chunks[0]), "rb") as audio:
            self.assertEqual(audio.getnchannels(), 2)
            self.assertEqual(audio.getnframes(), 4000)

    def test_mp3_input(self):
        source = self.root / "synthetic.mp3"
        subprocess.run(
            [str(FFMPEG), "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", str(self.source), str(source)], check=True, capture_output=True,
        )
        chunks = self.chunker.chunk_file(source, self.root / "mp3-out")
        self.assertEqual(len(chunks), 3)
        total_frames = 0
        for path in chunks:
            with wave.open(str(path), "rb") as audio:
                self.assertEqual((audio.getnchannels(), audio.getframerate()), (2, 16000))
                total_frames += audio.getnframes()
        self.assertAlmostEqual(total_frames / 16000, 2.5, delta=0.05)

    def test_concurrent_runs_are_isolated(self):
        output = self.root / "out"
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = list(pool.map(lambda _: self.chunker.chunk_file(self.source, output), range(2)))
        self.assertNotEqual(runs[0][0].parent, runs[1][0].parent)
        self.assertEqual(len(runs[0]), 3)
        self.assertEqual(len(runs[1]), 3)
        shutil.rmtree(runs[0][0].parent)
        self.assertTrue(all(path.is_file() for path in runs[1]))

    def test_corrupt_input_preserves_existing_outputs(self):
        output = self.root / "out"
        existing = self.chunker.chunk_file(self.source, output)
        corrupt = self.root / "corrupt.wav"
        corrupt.write_bytes(b"not an audio file")
        with self.assertRaisesRegex(RuntimeError, "Audio chunking failed"):
            self.chunker.chunk_file(corrupt, output)
        self.assertEqual(list(output.iterdir()), [existing[0].parent])
        self.assertTrue(all(path.is_file() for path in existing))

    def test_cli_json_output_and_failure(self):
        result = subprocess.run(
            [sys.executable, "-m", "audio_chunker", str(self.source), str(self.root / "cli"),
             "--chunk-minutes", str(1 / 60), "--ffmpeg", str(FFMPEG)],
            capture_output=True, text=True, check=True,
        )
        chunks = json.loads(result.stdout)
        self.assertEqual(len(chunks), 3)
        self.assertTrue(all(Path(path).is_file() for path in chunks))
        failed = subprocess.run(
            [sys.executable, "-m", "audio_chunker", str(self.root / "missing.wav"), str(self.root / "cli"),
             "--ffmpeg", str(FFMPEG)], capture_output=True, text=True,
        )
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, "")
        self.assertIn("missing or empty", failed.stderr)
        self.assertNotIn("Traceback", failed.stderr)


if __name__ == "__main__":
    unittest.main()
