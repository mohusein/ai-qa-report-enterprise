"""Content-based audio validation and safe transcription preparation."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SUPPORTED_AUDIO_FORMATS = {"mp3", "wav", "wave", "gsm", "ogg", "flac", "m4a", "aac"}
FORMAT_EXTENSIONS = {"mp3": ".mp3", "wav": ".wav", "wave": ".wav", "gsm": ".gsm",
                     "ogg": ".ogg", "flac": ".flac", "m4a": ".m4a", "aac": ".aac"}


class AudioValidationError(RuntimeError):
    pass


@dataclass(frozen=True)
class AudioProbe:
    format_name: str
    duration_seconds: float
    sample_rate: int | None
    channels: int | None
    bit_rate: int | None


def _ffmpeg_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    bundled = Path(__file__).resolve().parent / "ffmpeg" / "bin" / f"{name}.exe"
    if bundled.is_file():
        return str(bundled)
    raise FileNotFoundError(f"{name} was not found")


def probe_audio_format(source_path: str | Path) -> AudioProbe:
    path = Path(source_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise AudioValidationError("Audio file is missing or empty")
    command = [_ffmpeg_binary("ffprobe"), "-v", "error", "-show_entries",
               "format=format_name,duration,bit_rate:stream=codec_type,sample_rate,channels,bit_rate",
               "-of", "json", str(path)]
    try:
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        payload = json.loads(completed.stdout)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise AudioValidationError("Audio could not be decoded by FFprobe") from exc
    formats = str((payload.get("format") or {}).get("format_name") or "").casefold().split(",")
    detected = next((value for value in formats if value in SUPPORTED_AUDIO_FORMATS), "")
    if not detected:
        raise AudioValidationError(f"Unsupported audio format: {','.join(formats) or 'unknown'}")
    stream = next((item for item in payload.get("streams", []) if item.get("codec_type") == "audio"), {})
    try:
        duration = float((payload.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return AudioProbe(
        format_name=detected, duration_seconds=max(0.0, duration),
        sample_rate=int(stream["sample_rate"]) if stream.get("sample_rate") else None,
        channels=int(stream["channels"]) if stream.get("channels") else None,
        bit_rate=int(stream.get("bit_rate") or (payload.get("format") or {}).get("bit_rate"))
        if (stream.get("bit_rate") or (payload.get("format") or {}).get("bit_rate")) else None,
    )


def prepare_audio_for_transcription(source_path: str | Path) -> tuple[Path, AudioProbe, Path | None]:
    """Return a provider-safe path while preserving the original file."""
    source = Path(source_path)
    probe = probe_audio_format(source)
    expected = FORMAT_EXTENSIONS[probe.format_name]
    if source.suffix.casefold() == expected:
        return source, probe, None
    handle, temporary_name = tempfile.mkstemp(prefix="qa-audio-", suffix=expected)
    os.close(handle)
    Path(temporary_name).unlink(missing_ok=True)
    prepared = Path(temporary_name)
    shutil.copy2(source, prepared)
    return prepared, probe, prepared


def normalize_audio_for_retry(source_path: str | Path) -> Path:
    handle, temporary_name = tempfile.mkstemp(prefix="qa-normalized-", suffix=".wav")
    os.close(handle)
    target = Path(temporary_name)
    command = [_ffmpeg_binary("ffmpeg"), "-y", "-i", str(source_path),
               "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(target)]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        target.unlink(missing_ok=True)
        raise AudioValidationError("Audio normalization failed") from exc
    return target
