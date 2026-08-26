"""Provider-neutral speech-to-text support for recorded call audio."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from os import name
from pathlib import Path
from typing import Any, Protocol
from threading import Lock


from LocalDiarizationProvider import LocalDiarizationProvider

import config
from ingestion.Audio_Chunker import Audio_Chunker

@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    start: float | None = None
    end: float | None = None
    confidence: float | None = None
    avg_logprob: float | None = None
    no_speech_probability: float | None = None


@dataclass
class TranscriptionResult:
    text: str
    provider: str
    model: str
    segments: list[TranscriptSegment] = field(default_factory=list)
    language: str | None = None
    duration_seconds: int | None = None
    fallback_used: bool = False
    confidence: float | None = None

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
        self.model = model or config.LOCAL_WHISPER_MODEL

        self.diarizer = LocalDiarizationProvider(
            segmentation_model=config.SHERPA_SEGMENTATION_MODEL,
            embedding_model=config.SHERPA_EMBEDDING_MODEL,
        )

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


_local_whisper_model = None
_local_whisper_model_key = None
_local_whisper_lock = Lock()


class LocalWhisperTranscriptionProvider:
    """Run Faster-Whisper fully on the application host."""
    name = "local_whisper"

    def __init__(self, model: str | None = None):
        self.model = model or config.LOCAL_WHISPER_MODEL

    def _load_model(self):
        global _local_whisper_model, _local_whisper_model_key
        key = (
            self.model, config.LOCAL_WHISPER_DEVICE,
            config.LOCAL_WHISPER_COMPUTE_TYPE, config.LOCAL_WHISPER_CPU_THREADS,
            config.LOCAL_WHISPER_MODEL_DIR,
        )
        with _local_whisper_lock:
            if _local_whisper_model is None or _local_whisper_model_key != key:
                from faster_whisper import WhisperModel
                _local_whisper_model = WhisperModel(
                    self.model,
                    device=config.LOCAL_WHISPER_DEVICE,
                    compute_type=config.LOCAL_WHISPER_COMPUTE_TYPE,
                    cpu_threads=config.LOCAL_WHISPER_CPU_THREADS,
                    download_root=config.LOCAL_WHISPER_MODEL_DIR,
                )
                _local_whisper_model_key = key
        return _local_whisper_model

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        model = self._load_model()

        # Transcribe the audio with Faster-Whisper.
        raw_segments, info = model.transcribe(
            audio_path,
            language=config.TRANSCRIPTION_LANGUAGE or None,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
            initial_prompt=config.TRANSCRIPTION_PROMPT or None,
        )

        # Faster-Whisper returns a generator, so materialize it before
        # correlating the transcript with the diarization results.
        raw_segments = list(raw_segments)

        # Determine who is speaking throughout the recording.
        speaker_turns = self.diarizer.diarize(audio_path)

        segments: list[TranscriptSegment] = []

        for segment in raw_segments:
            text = str(segment.text or "").strip()

            if not text:
                continue

            start = float(segment.start)
            end = float(segment.end)

            # Match this Whisper timestamp range to the speaker with
            # the greatest overlapping diarization range.
            # Match the Whisper segment to the diarized speaker.
            speaker = self.diarizer.speaker_for_segment(
                start,
                end,
                speaker_turns
            )

            segments.append(
                TranscriptSegment(
                    speaker=speaker,
                    text=text,
                    start=start,
                    end=end,
                )
            )

        flat_text = " ".join(
            segment.text
            for segment in segments
            if segment.text
        ).strip()

        duration = getattr(info, "duration", None)

        if duration is None and segments:
            duration = max(
                segment.end or 0
                for segment in segments
            )

        return TranscriptionResult(
            text=_turn_text(segments, flat_text),
            provider=self.name,
            model=self.model,
            segments=segments,
            language=str(
                getattr(info, "language", None)
                or config.TRANSCRIPTION_LANGUAGE
                or ""
            ) or None,
            duration_seconds=(
                max(0, round(float(duration)))
                if duration is not None
                else None
            ),
        )

class WhisperServiceUnavailable(RuntimeError):
    """The replaceable remote Whisper worker cannot currently accept work."""


class WhisperServiceError(RuntimeError):
    """The remote Whisper worker rejected or returned invalid work."""


class RemoteWhisperTranscriptionProvider:
    name = "whisper_api"

    def __init__(self, model: str | None = None):
        self.model = model or config.TRANSCRIPTION_MODEL or "remote"

    def health(self) -> dict:
        if not config.WHISPER_API_URL or not config.WHISPER_API_KEY:
            raise WhisperServiceUnavailable("Whisper service is not configured")
        import httpx
        try:
            response = httpx.get(
                f"{config.WHISPER_API_URL}/health",
                headers={"X-API-Key": config.WHISPER_API_KEY},
                timeout=min(config.WHISPER_TIMEOUT, 10),
            )
            response.raise_for_status()
            return response.json()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise WhisperServiceUnavailable("Whisper service is offline") from exc
        except httpx.HTTPError as exc:
            raise WhisperServiceError("Whisper health check failed") from exc

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        if not config.WHISPER_API_URL or not config.WHISPER_API_KEY:
            raise WhisperServiceUnavailable("Whisper service is not configured")
        import httpx

        path = Path(audio_path)
        recording_id = path.stem
        try:
            with path.open("rb") as audio:
                response = httpx.post(
                    f"{config.WHISPER_API_URL}/v1/transcriptions",
                    headers={
                        "X-API-Key": config.WHISPER_API_KEY,
                        "X-Recording-ID": recording_id,
                    },
                    files={"audio": (path.name, audio, "application/octet-stream")},
                    timeout=httpx.Timeout(config.WHISPER_TIMEOUT, connect=min(10, config.WHISPER_TIMEOUT)),
                )
            if response.status_code >= 500:
                raise WhisperServiceUnavailable("Whisper service failed temporarily")
            response.raise_for_status()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise WhisperServiceUnavailable("Whisper service is offline or timed out") from exc
        except WhisperServiceUnavailable:
            raise
        except httpx.HTTPStatusError as exc:
            raise WhisperServiceError(
                f"Whisper service rejected the request with status {exc.response.status_code}"
            ) from exc

        try:
            payload = response.json()
            if payload.get("processing_status") != "completed":
                raise ValueError("Remote job did not complete")
            if payload.get("recording_id") != recording_id:
                raise ValueError("Remote recording ID mismatch")
            segments = [
                TranscriptSegment(
                    speaker="UNKNOWN",
                    text=str(item.get("text") or "").strip(),
                    start=item.get("start"),
                    end=item.get("end"),
                    confidence=item.get("confidence"),
                    avg_logprob=item.get("avg_logprob"),
                    no_speech_probability=item.get("no_speech_probability"),
                )
                for item in (payload.get("timestamps") or [])
                if str(item.get("text") or "").strip()
            ]
            transcript = str(payload.get("transcript") or "").strip()
            return TranscriptionResult(
                text=_turn_text(segments, transcript),
                provider=self.name,
                model=str(payload.get("model") or self.model),
                segments=segments,
                language=payload.get("language"),
                duration_seconds=(
                    max(0, round(float(payload["duration_seconds"])))
                    if payload.get("duration_seconds") is not None else None
                ),
                confidence=payload.get("confidence"),
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise WhisperServiceError("Whisper service returned an invalid response") from exc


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

    if name in {"local_whisper", "faster_whisper", "whisper"}:
        return LocalWhisperTranscriptionProvider()

    if name in {"whisper_api", "remote_whisper"}:
        return RemoteWhisperTranscriptionProvider()

    raise ValueError(
        "TRANSCRIPTION_PROVIDER must be "
        "'whisper_api', 'local_whisper', 'openai', or 'deepgram'."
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