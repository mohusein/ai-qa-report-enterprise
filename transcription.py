"""Provider-neutral speech-to-text support for recorded call audio."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

import config


@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    start: float | None = None
    end: float | None = None


@dataclass
class TranscriptionResult:
    text: str
    provider: str
    model: str
    segments: list[TranscriptSegment] = field(default_factory=list)
    language: str | None = None
    duration_seconds: int | None = None
    fallback_used: bool = False

    def segments_as_dicts(self) -> list[dict]:
        return [asdict(segment) for segment in self.segments]


class TranscriptionProvider(Protocol):
    name: str

    def transcribe(self, audio_path: str) -> TranscriptionResult: ...


def _value(item: Any, key: str, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _turn_text(segments: list[TranscriptSegment], fallback: str) -> str:
    if not segments:
        return fallback.strip()
    lines: list[str] = []
    active_speaker: str | None = None
    active_words: list[str] = []
    for segment in segments:
        text = segment.text.strip()
        if not text:
            continue
        speaker = segment.speaker or "UNKNOWN"
        if speaker != active_speaker:
            if active_words:
                lines.append(f"Speaker {active_speaker}: {' '.join(active_words)}")
            active_speaker = speaker
            active_words = [text]
        else:
            active_words.append(text)
    if active_words:
        lines.append(f"Speaker {active_speaker}: {' '.join(active_words)}")
    return "\n".join(lines) or fallback.strip()


class OpenAITranscriptionProvider:
    name = "openai"

    def __init__(self, model: str | None = None):
        self.model = model or config.TRANSCRIPTION_MODEL

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY is required for OpenAI transcription.")
        path = Path(audio_path)
        if path.stat().st_size > 25 * 1024 * 1024:
            raise ValueError(
                "OpenAI transcription accepts files up to 25 MB; split this recording first."
            )
        from openai import OpenAI

        client = OpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
        request: dict[str, Any] = {"model": self.model}
        if config.TRANSCRIPTION_LANGUAGE:
            request["language"] = config.TRANSCRIPTION_LANGUAGE

        if self.model == "whisper-1":
            request.update({
                "response_format": "verbose_json",
                "timestamp_granularities": ["segment"],
            })
            if config.TRANSCRIPTION_PROMPT:
                request["prompt"] = config.TRANSCRIPTION_PROMPT[:1000]
        elif self.model == "gpt-4o-transcribe-diarize":
            request.update({
                "response_format": "diarized_json",
                "chunking_strategy": "auto",
            })
        else:
            request["response_format"] = "json"
            if config.TRANSCRIPTION_PROMPT:
                request["prompt"] = config.TRANSCRIPTION_PROMPT

        with path.open("rb") as audio:
            response = client.audio.transcriptions.create(file=audio, **request)

        flat_text = str(_value(response, "text", "") or "").strip()
        segments: list[TranscriptSegment] = []
        for raw in _value(response, "segments", []) or []:
            speaker = str(_value(raw, "speaker", "UNKNOWN") or "UNKNOWN")
            segments.append(TranscriptSegment(
                speaker=speaker,
                text=str(_value(raw, "text", "") or "").strip(),
                start=_value(raw, "start"),
                end=_value(raw, "end"),
            ))
        duration = _value(response, "duration")
        if duration is None and segments:
            duration = max((segment.end or 0) for segment in segments)
        try:
            duration_seconds = max(0, round(float(duration))) if duration is not None else None
        except (TypeError, ValueError):
            duration_seconds = None
        language = _value(response, "language")
        return TranscriptionResult(
            text=_turn_text(segments, flat_text),
            provider=self.name,
            model=self.model,
            segments=segments,
            language=str(language) if language else None,
            duration_seconds=duration_seconds,
        )


class DeepgramTranscriptionProvider:
    name = "deepgram"
    model = "nova-2"

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        from deepgram import DeepgramClient

        client = DeepgramClient(api_key=config.load_key(config.DEEPGRAM_KEY_FILE))
        with open(audio_path, "rb") as audio:
            response = client.listen.v1.media.transcribe_file(
                request=audio.read(), model=self.model, smart_format=True,
                diarize=True, punctuate=True,
            )
        if hasattr(response, "to_dict"):
            response = response.to_dict()
        elif hasattr(response, "dict"):
            response = response.dict()
        alternative = response["results"]["channels"][0]["alternatives"][0]
        words = alternative.get("words") or []
        segments = [TranscriptSegment(
            speaker=str(word.get("speaker", "UNKNOWN")),
            text=str(word.get("punctuated_word") or word.get("word") or ""),
            start=word.get("start"), end=word.get("end"),
        ) for word in words]
        duration = (response.get("metadata") or {}).get("duration")
        try:
            duration_seconds = max(0, round(float(duration))) if duration is not None else None
        except (TypeError, ValueError):
            duration_seconds = None
        return TranscriptionResult(
            text=_turn_text(segments, alternative.get("transcript", "")),
            provider=self.name,
            model=self.model,
            segments=segments,
            duration_seconds=duration_seconds,
        )


def _provider(name: str) -> TranscriptionProvider:
    if name == "openai":
        return OpenAITranscriptionProvider()
    if name == "deepgram":
        return DeepgramTranscriptionProvider()
    raise ValueError("TRANSCRIPTION_PROVIDER must be 'openai' or 'deepgram'.")


def transcribe_audio(audio_path: str) -> TranscriptionResult:
    primary = _provider(config.TRANSCRIPTION_PROVIDER)
    try:
        return primary.transcribe(audio_path)
    except Exception:
        fallback_name = config.TRANSCRIPTION_FALLBACK_PROVIDER
        if not config.ENABLE_TRANSCRIPTION_FALLBACK or fallback_name == primary.name:
            raise
        result = _provider(fallback_name).transcribe(audio_path)
        result.fallback_used = True
        return result
