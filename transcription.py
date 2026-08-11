"""Provider-neutral speech-to-text support for recorded call audio."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from os import name
from pathlib import Path
from typing import Any, Protocol

from faster_whisper import WhisperModel

import config
from ingestion.Audio_Chunker import Audio_Chunker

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


    # breaks it up into three methods, init(), transcribe(), and transcribe_single_file()
    # This is to implement the file chunker.
    def transcribe(self, audio_path: str) -> TranscriptionResult:
        if not config.OPENAI_API_KEY:
            raise RuntimeError(
                "OPENAI_API_KEY is required for OpenAI transcription."
            )

        path = Path(audio_path)

        # Files at or below the API limit can be sent directly.
        if path.stat().st_size <= 25 * 1024 * 1024:
            return self._transcribe_single_file(path)

        # Large files need to be split before transcription.
        chunker = Audio_Chunker(chunk_minutes=5)

        chunk_dir = path.parent / f"{path.stem}_chunks"

        chunks = chunker.chunk_file(
            path,
            chunk_dir,
        )

        if not chunks:
            raise RuntimeError(
                f"No audio chunks were created for {path}"
            )

        results: list[TranscriptionResult] = []

        for index, chunk in enumerate(chunks, start=1):
            print(
                f"Transcribing chunk {index}/{len(chunks)}: {chunk}",
                flush=True,
            )

            results.append(
                self._transcribe_single_file(chunk)
            )

        combined_text = "\n".join(
            result.text.strip()
            for result in results
            if result.text.strip()
        )

        combined_segments: list[TranscriptSegment] = []

        for result in results:
            combined_segments.extend(result.segments)

        durations = [
            result.duration_seconds
            for result in results
            if result.duration_seconds is not None
        ]

        total_duration = sum(durations) if durations else None

        return TranscriptionResult(
            text=combined_text,
            provider=self.name,
            model=self.model,
            segments=combined_segments,
            language=results[0].language if results else None,
            duration_seconds=total_duration,
        )

    def _transcribe_single_file(
            self,
            path: Path,
    ) -> TranscriptionResult:

        # must transcribe files 25 MB
        if path.stat().st_size > 25 * 1024 * 1024:
            raise ValueError(
                f"Audio chunk is still larger than 25 MB: "
                f"{path} "
                f"({path.stat().st_size / (1024 * 1024):.1f} MB)"
            )

        from openai import OpenAI

        client = OpenAI(
            api_key=config.OPENAI_API_KEY,
            base_url=config.OPENAI_BASE_URL,
        )

        request: dict[str, Any] = {
            "model": self.model
        }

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
            response = client.audio.transcriptions.create(
                file=audio,
                **request,
            )

        flat_text = str(
            _value(response, "text", "") or ""
        ).strip()

        segments: list[TranscriptSegment] = []

        for raw in _value(response, "segments", []) or []:
            speaker = str(
                _value(raw, "speaker", "UNKNOWN") or "UNKNOWN"
            )

            segments.append(
                TranscriptSegment(
                    speaker=speaker,
                    text=str(
                        _value(raw, "text", "") or ""
                    ).strip(),
                    start=_value(raw, "start"),
                    end=_value(raw, "end"),
                )
            )

        duration = _value(response, "duration")

        if duration is None and segments:
            duration = max(
                (segment.end or 0)
                for segment in segments
            )

        try:
            duration_seconds = (
                max(0, round(float(duration)))
                if duration is not None
                else None
            )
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


# uses local whisper as a text to speech api
class LocalWhisperTranscriptionProvider:
    name = "local_whisper"

    # constructor
    def __init__(self, model_name: str = "small"):
        self.model_name = model_name
        self.model = WhisperModel(
            model_name,
            device="cpu",        # right now, this will run on a local desktop pc. inevitably, it will have to run on a server with a nvidia gpu
            compute_type="int8", # CPU-friendly 8-bit quantization
        )

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        segments, info = self.model.transcribe(audio_path)

        transcript_segments: list[TranscriptSegment] = []

        for segment in segments:
            transcript_segments.append(
                TranscriptSegment(
                    speaker="UNKNOWN", # temporary
                    text=segment.text.strip(),
                    start=segment.start,
                    end=segment.end,
                )
            )

        transcript_text = " ".join(
            segment.text
            for segment in transcript_segments
            if segment.text
        ).strip()

        duration = None

        if transcript_segments:
            duration = max(
                segment.end or 0
                for segment in transcript_segments
            )

        return TranscriptionResult(
            text=transcript_text,
            provider=self.name,
            model=self.model_name,
            segments=transcript_segments,
            language=info.language,
            duration_seconds=(
                round(duration)
                if duration is not None
                else None
            ),
        )

# what AI provider is the text to speech engine going to use
def _provider(name: str) -> TranscriptionProvider:
    if name == "openai":
        return OpenAITranscriptionProvider()
    if name == "deepgram":
        return DeepgramTranscriptionProvider()
    if name == "local_whisper":
        return LocalWhisperTranscriptionProvider()

    raise ValueError(
        "TRANSCRIPTION_PROVIDER must be "
        "'openai', 'deepgram', or 'local_whisper'."
    )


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