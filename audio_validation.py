"""Content-based audio validation and safe transcription preparation."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SUPPORTED_AUDIO_FORMATS = {"mp3", "wav", "wave", "gsm", "ogg", "flac", "m4a", "aac"}
FORMAT_EXTENSIONS = {
    "mp3": ".mp3",
    "wav": ".wav",
    "wave": ".wav",
    "gsm": ".gsm",
    "ogg": ".ogg",
    "flac": ".flac",
    "m4a": ".m4a",
    "aac": ".aac",
}


class AudioValidationError(RuntimeError):
    """Audio cannot be validated or prepared for transcription."""


@dataclass(frozen=True)
class AudioProbe:
    format_name: str
    duration_seconds: float
    sample_rate: int | None
    channels: int | None
    bit_rate: int | None


def _ffmpeg_binary(name: str) -> str:
    """Locate FFmpeg tools without depending on the working directory."""
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError(f"Unsupported audio tool: {name}")

    variable = "FFPROBE_BINARY" if name == "ffprobe" else "FFMPEG_BINARY"
    configured = os.getenv(variable, "").strip().strip('"')
    if configured:
        path = Path(os.path.expandvars(configured)).expanduser()
        if path.is_file():
            return str(path.resolve())
        resolved = shutil.which(str(path))
        if resolved:
            return resolved
        raise FileNotFoundError(
            f"{variable} points to a missing executable: {configured}"
        )

    filenames = (
        (f"{name}.exe", name) if os.name == "nt" else (name, f"{name}.exe")
    )
    candidates = []
    ffmpeg_setting = os.getenv("FFMPEG_BINARY", "").strip().strip('"')
    if name == "ffprobe" and ffmpeg_setting:
        ffmpeg_path = Path(os.path.expandvars(ffmpeg_setting)).expanduser()
        resolved = shutil.which(str(ffmpeg_path))
        if resolved:
            ffmpeg_path = Path(resolved)
        candidates.extend(ffmpeg_path.parent / filename for filename in filenames)

    discovered = shutil.which(name)
    if discovered:
        return discovered
    if name == "ffprobe":
        discovered_ffmpeg = shutil.which("ffmpeg")
        if discovered_ffmpeg:
            directory = Path(discovered_ffmpeg).parent
            candidates.extend(directory / filename for filename in filenames)

    project_root = Path(__file__).resolve().parent
    for directory in (project_root / "ffmpeg" / "bin", project_root / "ffmpeg"):
        candidates.extend(directory / filename for filename in filenames)
    for filename in filenames:
        candidates.extend(
            sorted((project_root / "ffmpeg").glob(f"*/bin/{filename}"))
        )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())

    raise FileNotFoundError(
        f"{name} was not found. Set {variable} to its executable path, "
        f"or place it in {project_root / 'ffmpeg' / 'bin'}."
    )


def _positive_integer(value: object) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _positive_duration(value: object) -> float | None:
    try:
        duration = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return duration if math.isfinite(duration) and duration > 0 else None


def probe_audio_format(source_path: str | Path) -> AudioProbe:
    path = Path(source_path).expanduser().resolve()
    if not path.is_file() or path.stat().st_size == 0:
        raise AudioValidationError("Audio file is missing or empty")

    command = [
        _ffmpeg_binary("ffprobe"),
        "-v", "error",
        "-show_entries",
        "format=format_name,duration,bit_rate:"
        "stream=codec_type,duration,sample_rate,channels,bit_rate",
        "-of", "json",
        str(path),
    ]
    try:
        completed = subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=30
        )
        payload = json.loads(completed.stdout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise AudioValidationError("Audio could not be inspected by FFprobe") from exc
    if not isinstance(payload, dict):
        raise AudioValidationError("FFprobe returned an invalid response")

    format_data = payload.get("format") or {}
    if not isinstance(format_data, dict):
        raise AudioValidationError("FFprobe returned invalid format information")
    formats = str(format_data.get("format_name") or "").casefold().split(",")
    detected = next(
        (value for value in formats if value in SUPPORTED_AUDIO_FORMATS), ""
    )
    if not detected:
        raise AudioValidationError(
            f"Unsupported audio format: {','.join(formats) or 'unknown'}"
        )

    streams = payload.get("streams") or []
    if not isinstance(streams, list):
        raise AudioValidationError("FFprobe returned invalid stream information")
    stream = next(
        (
            item for item in streams
            if isinstance(item, dict) and item.get("codec_type") == "audio"
        ),
        None,
    )
    if stream is None:
        raise AudioValidationError("No audio stream was found")

    # Use the selected audio stream's duration when available. Some containers
    # include other streams whose duration differs from the recorded audio.
    duration = _positive_duration(stream.get("duration"))
    if duration is None:
        duration = _positive_duration(format_data.get("duration"))
    if duration is None:
        raise AudioValidationError("Audio duration must be finite and positive")

    return AudioProbe(
        format_name=detected,
        duration_seconds=duration,
        sample_rate=_positive_integer(stream.get("sample_rate")),
        channels=_positive_integer(stream.get("channels")),
        bit_rate=(
            _positive_integer(stream.get("bit_rate"))
            or _positive_integer(format_data.get("bit_rate"))
        ),
    )


def prepare_audio_for_transcription(
    source_path: str | Path,
) -> tuple[Path, AudioProbe, Path | None]:
    """Return a correctly named path while preserving the original file."""
    source = Path(source_path).expanduser().resolve()
    probe = probe_audio_format(source)
    expected = FORMAT_EXTENSIONS[probe.format_name]
    if source.suffix.casefold() == expected:
        return source, probe, None

    handle, temporary_name = tempfile.mkstemp(prefix="qa-audio-", suffix=expected)
    os.close(handle)
    prepared = Path(temporary_name)
    try:
        shutil.copy2(source, prepared)
    except Exception:
        prepared.unlink(missing_ok=True)
        raise
    return prepared, probe, prepared


def normalize_audio_for_retry(source_path: str | Path) -> Path:
    """Create a 16 kHz, two-channel WAV for the transcription retry."""
    source = Path(source_path).expanduser().resolve()
    if not source.is_file() or source.stat().st_size == 0:
        raise AudioValidationError("Audio file is missing or empty")
    executable = _ffmpeg_binary("ffmpeg")
    handle, temporary_name = tempfile.mkstemp(
        prefix="qa-normalized-", suffix=".wav"
    )
    os.close(handle)
    target = Path(temporary_name)
    command = [
        executable,
        "-nostdin", "-hide_banner", "-loglevel", "error",
        "-y", "-i", str(source),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-ac", "2", "-ar", "16000", "-c:a", "pcm_s16le",
        str(target),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
        if not target.is_file() or target.stat().st_size <= 44:
            raise AudioValidationError("Audio normalization produced no usable audio")
    except subprocess.CalledProcessError as exc:
        target.unlink(missing_ok=True)
        detail = (exc.stderr or "FFmpeg returned a nonzero exit status").strip()[-2000:]
        raise AudioValidationError(f"Audio normalization failed: {detail}") from exc
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target
