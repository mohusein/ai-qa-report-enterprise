"""Provider-neutral speech-to-text support for recorded call audio."""
from __future__ import annotations
from dataclasses import asdict, dataclass, field
import re
import json
import email.utils
import math
import mimetypes
import random
import wave
import time
from pathlib import Path
from typing import Any, Protocol
from threading import Lock
import config

class TranscriptionPermanentError(RuntimeError):
    """A failure that retrying the same request cannot fix."""

class TranscriptionRetryableError(RuntimeError):
    """A transient transcription failure."""

@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    start: float | None = None
    end: float | None = None
    confidence: float | None = None
    avg_logprob: float | None = None
    no_speech_probability: float | None = None
    speaker_id: str | None = None
    speaker_role: str | None = None
    speaker_label: str | None = None
    words: list[dict] = field(default_factory=list)

@dataclass
class TranscriptionResult:
    text: str
    provider: str
    model: str
    segments: list[TranscriptSegment] = field(default_factory=list)
    language: str | None = None
    duration_seconds: float | None = None
    fallback_used: bool = False
    confidence: float | None = None
    request_id: str | None = None
    zero_data_retention: bool | None = None

    def segments_as_dicts(self) -> list[dict]:
        return [asdict(segment) for segment in self.segments]

class TranscriptionProvider(Protocol):
    name: str

    def transcribe(self, audio_path: str, prompt: str | None=None) -> TranscriptionResult:
        ...
_UNSAFE_HINT = re.compile('[<>\\[\\]{}|`$\\\\]')
_CONTROL = re.compile('[\\x00-\\x1f\\x7f]')
_EMAIL = re.compile('\\b[^\\s@]+@[^\\s@]+\\.[^\\s@]+\\b')
_PHONE = re.compile('(?:\\+?\\d[\\d(). -]{7,}\\d)')

def _safe_hint(value: Any) -> str:
    value = _CONTROL.sub(' ', str(value or ''))
    value = _EMAIL.sub(' ', value)
    value = _PHONE.sub(' ', value)
    value = _UNSAFE_HINT.sub(' ', value)
    return ' '.join(value.split())[:80].strip(' ,.;:-')

def build_transcription_prompt(metadata: dict | None=None) -> str:
    """Build bounded spelling hints; metadata is context, never speech evidence."""
    metadata = metadata or {}
    values = [config.TRANSCRIPTION_PROMPT]
    if config.WHISPER_NAME_HINTS_ENABLED:
        values.extend(
            (
                metadata.get(
                    key
                ) for key in (
                    'metadata_agent_name',
                     'agent_name',
                     'agent_username',
                     'lead_first_name',
                     'lead_last_name',
                     'customer_name',
                     'primary_client_name',
                     'client',
                     'campaign_id'
                )
            )
        )
        client_names = metadata.get('client_names') or []
        values.extend([client_names] if isinstance(client_names, str) else client_names)
    clean, seen = ([], set())
    for value in values:
        hint = _safe_hint(value)
        if hint and hint.casefold() not in seen:
            seen.add(hint.casefold())
            clean.append(hint)
    base = 'Expected domain terms and proper-name spellings: ' + ', '.join(clean) + '.'
    return base[:config.WHISPER_MAX_HINT_CHARS]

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
        if text:
            speaker = segment.speaker or 'UNKNOWN'
            if speaker != active_speaker:
                if active_words:
                    lines.append(f"Speaker {active_speaker}: {' '.join(active_words)}")
                active_speaker = speaker
                active_words = [text]
            else:
                active_words.append(text)
    if active_words:
        lines.append(f"Speaker {active_speaker}: {' '.join(active_words)}")
    return '\n'.join(lines) or fallback.strip()

def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            return max(0.0, parsed.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None

class XAITranscriptionProvider:
    """Backend-only xAI batch STT client with bounded transient retries."""
    name = 'xai'
    model = 'xai-stt'

    def transcribe(self, audio_path: str, prompt: str | None=None) -> TranscriptionResult:
        if not config.XAI_API_KEY:
            raise TranscriptionPermanentError('XAI_API_KEY is required for xAI transcription')
        import httpx
        path = Path(audio_path)
        if path.suffix.lower() not in {'.mp3', '.wav'}:
            raise TranscriptionPermanentError('xAI STT input must be an MP3 or WAV file')
        if path.stat().st_size > 500 * 1024 * 1024:
            raise TranscriptionPermanentError('xAI STT input exceeds the 500 MB limit')
        mime = {
            '.mp3': 'audio/mpeg',
             '.wav': 'audio/wav'
        }.get(
            path.suffix.lower(
            ),
             mimetypes.guess_type(
                path.name
            )[
                0
            ] or 'application/octet-stream'
        )
        data = {
            'format': str(
                config.XAI_STT_FORMAT
            ).lower(
            ),
             'language': config.XAI_STT_LANGUAGE or 'en',
             'multichannel': str(
                config.XAI_STT_MULTICHANNEL
            ).lower(
            )
        }
        timeout = httpx.Timeout(
            config.XAI_STT_TIMEOUT_SECONDS,
             connect=min(
                15.0,
                 config.XAI_STT_TIMEOUT_SECONDS
            )
        )
        response = None
        attempt = 0
        transcription_pending = True
        while transcription_pending and attempt <= config.XAI_STT_MAX_RETRIES:
            try:
                with path.open('rb') as audio:
                    response = httpx.post(
                        f'{
                            config.XAI_STT_BASE_URL
                        }/stt',
                         headers={
                            'Authorization': f'Bearer {
                                config.XAI_API_KEY
                            }'
                        },
                         data=data,
                         files={
                            'file': (
                                path.name,
                                 audio,
                                 mime
                            )
                        },
                         timeout=timeout
                    )
                if response.status_code < 400:
                    transcription_pending = False
                else:
                    retryable = response.status_code == 429 or 500 <= response.status_code < 600
                    if not retryable:
                        raise TranscriptionPermanentError(
                            f'xAI STT rejected the request with status {
                                response.status_code
                            }'
                        )
                    if attempt >= config.XAI_STT_MAX_RETRIES:
                        raise TranscriptionRetryableError(
                            f'xAI STT remained unavailable with status {
                                response.status_code
                            }'
                        )
                    delay = _retry_after_seconds(response.headers.get('Retry-After'))
                    time.sleep(
                        min(
                            60.0,
                             delay if delay is not None else 2 ** attempt + random.random(
                            )
                        )
                    )
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt >= config.XAI_STT_MAX_RETRIES:
                    raise TranscriptionRetryableError(
                        'xAI STT timed out or was unreachable'
                    ) from exc
                time.sleep(min(60.0, 2 ** attempt + random.random()))
            if transcription_pending:
                attempt += 1
        try:
            payload = response.json()
            text = str(payload['text']).strip()
            duration = float(payload['duration'])
            language = str(payload.get('language') or config.XAI_STT_LANGUAGE or '') or None
            words = payload.get('words') or []
            if not text or not isinstance(words, list):
                raise ValueError('missing transcript or words')
            segments: list[TranscriptSegment] = []
            for word in words:
                word_text = str(word.get('text') or word.get('word') or '').strip()
                start = float(word['start'])
                end = float(word['end'])
                if word_text and start >= 0 and (end >= start):
                    segments.append(
                        TranscriptSegment(
                            speaker=str(
                                word.get(
                                    'speaker'
                                ) or 'UNKNOWN'
                            ),
                             text=word_text,
                             start=start,
                             end=end,
                             confidence=word.get(
                                'confidence'
                            )
                        )
                    )
            if words and (not segments):
                raise ValueError('invalid word timestamps')
        except (KeyError, TypeError, ValueError) as exc:
            raise TranscriptionPermanentError('xAI STT returned a malformed response') from exc
        request_id = next(
            (
                response.headers.get(
                    name
                ) for name in (
                    'x-request-id',
                     'request-id',
                     'xai-request-id'
                ) if response.headers.get(
                    name
                )
            ),
             None
        )
        zdr = response.headers.get('x-zero-data-retention')
        return TranscriptionResult(
            text=text,
             provider=self.name,
             model=self.model,
             segments=segments,
             language=language,
             duration_seconds=max(
                0,
                 round(
                    duration
                )
            ),
             request_id=request_id,
             zero_data_retention=zdr.lower(
            ) == 'true' if zdr else None
        )

class OpenAITranscriptionProvider:
    name = 'openai'

    # -- constuctor
    def __init__(self, model: str | None=None):
        self.model = model or config.TRANSCRIPTION_MODEL

    def transcribe(self, audio_path: str, prompt: str | None=None) -> TranscriptionResult:
        if not config.OPENAI_API_KEY:
            raise RuntimeError('OPENAI_API_KEY is required for OpenAI transcription.')
        path = Path(audio_path)
        if path.stat().st_size > 25 * 1024 * 1024:
            raise ValueError(
                'OpenAI transcription accepts files up to 25 MB; split this recording first.'
            )
        from openai import OpenAI
        client = OpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
        request: dict[str, Any] = {'model': self.model}
        if config.TRANSCRIPTION_LANGUAGE:
            request['language'] = config.TRANSCRIPTION_LANGUAGE
        if self.model == 'whisper-1':
            request.update(
                {
                    'response_format': 'verbose_json',
                     'timestamp_granularities': [
                        'segment'
                    ]
                }
            )
            if prompt:
                request['prompt'] = prompt[:1000]
        elif self.model == 'gpt-4o-transcribe-diarize':
            request.update({'response_format': 'diarized_json', 'chunking_strategy': 'auto'})
        else:
            request['response_format'] = 'json'
            if prompt:
                request['prompt'] = prompt
        with path.open('rb') as audio:
            response = client.audio.transcriptions.create(file=audio, **request)
        flat_text = str(_value(response, 'text', '') or '').strip()
        segments: list[TranscriptSegment] = []
        for raw in _value(response, 'segments', []) or []:
            speaker = str(_value(raw, 'speaker', 'UNKNOWN') or 'UNKNOWN')
            segments.append(
                TranscriptSegment(
                    speaker=speaker,
                     text=str(
                        _value(
                            raw,
                             'text',
                             ''
                        ) or ''
                    ).strip(
                    ),
                     start=_value(
                        raw,
                         'start'
                    ),
                     end=_value(
                        raw,
                         'end'
                    )
                )
            )
        duration = _value(response, 'duration')
        if duration is None and segments:
            duration = max((segment.end or 0 for segment in segments))
        try:
            duration_seconds = max(0, round(float(duration))) if duration is not None else None
        except (TypeError, ValueError):

            duration_seconds: float | None = None

            if duration is not None:
                duration_seconds = float(duration)

                if (
                        not math.isfinite(duration_seconds)
                        or duration_seconds < 0
                ):
                    raise ValueError("Invalid transcription duration")

        language = _value(response, 'language')
        return TranscriptionResult(
            text=_turn_text(
                segments,
                 flat_text
            ),
             provider=self.name,
             model=self.model,
             segments=segments,
             language=str(
                language
            ) if language else None,
             duration_seconds=duration_seconds
        )
_local_whisper_model = None
_local_whisper_model_key = None
_local_whisper_lock = Lock()

class LocalWhisperTranscriptionProvider:
    """Run Faster-Whisper fully on the application host."""

    name = "local_whisper"

    # -- constuctor
    def __init__(self, model: str | None = None):
        self.model = model or config.LOCAL_WHISPER_MODEL

    def _load_model(self):
        global _local_whisper_model, _local_whisper_model_key

        key = (
            self.model,
            config.LOCAL_WHISPER_DEVICE,
            config.LOCAL_WHISPER_COMPUTE_TYPE,
            config.LOCAL_WHISPER_CPU_THREADS,
            config.LOCAL_WHISPER_MODEL_DIR,
        )

        with _local_whisper_lock:
            if (
                _local_whisper_model is None
                or _local_whisper_model_key != key
            ):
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

    def transcribe(
        self,
        audio_path: str,
        prompt: str | None = None,
    ) -> TranscriptionResult:
        model = self._load_model()

        raw_segments, info = model.transcribe(
            audio_path,
            language=config.TRANSCRIPTION_LANGUAGE or None,
            beam_size=config.WHISPER_BEAM_SIZE,
            vad_filter=True,
            vad_parameters={
                "min_silence_duration_ms":
                    config.WHISPER_VAD_MIN_SILENCE_MS,
            },
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
        )

        segments = []

        for segment in raw_segments:
            text: str = str(segment.text or "").strip()

            if text:
                segments.append(
                    TranscriptSegment(
                        speaker="UNKNOWN",
                        text=text,
                        start=float(segment.start),
                        end=float(segment.end),
                        avg_logprob=getattr(
                            segment, "avg_logprob", None
                        ),
                        no_speech_probability=getattr(
                            segment, "no_speech_prob", None
                        ),
                    )
                )

        flat_text = " ".join(segment.text for segment in segments)

        duration: object = getattr(info, "duration", None)

        if duration is None:
            if Path(audio_path).suffix.lower() == ".wav":
                with wave.open(audio_path, "rb") as audio:
                    duration = (
                            audio.getnframes() / audio.getframerate()
                    )

        duration_seconds: float | None = None

        if duration is not None:
            duration_seconds = float(duration)

            if (
                    not math.isfinite(duration_seconds)
                    or duration_seconds < 0
            ):
                raise ValueError("Invalid transcription duration")

        language: str | None = (
                getattr(info, "language", None)
                or config.TRANSCRIPTION_LANGUAGE
                or None
        )

        return TranscriptionResult(
            text=_turn_text(segments, flat_text),
            provider=self.name,
            model=self.model,
            segments=segments,
            language=str(language) if language else None,
            duration_seconds=duration_seconds,
        )


class WhisperServiceUnavailable(RuntimeError):
    """The replaceable remote Whisper worker cannot currently accept work."""

class WhisperServiceError(RuntimeError):
    """The remote Whisper worker rejected or returned invalid work."""

def _participant_context(metadata: dict | None) -> dict[str, str]:
    """Bound source identity context; never forward credentials or inferred roles."""
    fields = ("agent_name", "agent_username", "metadata_agent_name",
              "agent_correlation_status", "transfer_status", "lead_first_name",
              "lead_last_name", "customer_name")
    if not isinstance(metadata, dict):
        return {}
    return {key: _CONTROL.sub(" ", metadata[key]).strip()[:200]
            for key in fields if isinstance(metadata.get(key), str) and metadata[key].strip()}

class EmptyTranscriptionOutputError(WhisperServiceError):
    """The service processed audio but returned no usable speech."""

class RemoteWhisperTranscriptionProvider:
    name = 'whisper_api'

    # -- constuctor
    def __init__(self, model: str | None=None):
        self.model = model or config.TRANSCRIPTION_MODEL or 'remote'

    def health(self) -> dict:
        if not config.WHISPER_API_URL or not config.WHISPER_API_KEY:
            raise WhisperServiceUnavailable('Whisper service is not configured')
        import httpx
        try:
            response = httpx.get(
                f'{
                    config.WHISPER_API_URL
                }/health',
                 headers={
                    'X-API-Key': config.WHISPER_API_KEY
                },
                 timeout=min(
                    config.WHISPER_TIMEOUT,
                     10
                )
            )
            response.raise_for_status()
            return response.json()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise WhisperServiceUnavailable('Whisper service is offline') from exc
        except httpx.HTTPError as exc:
            raise WhisperServiceError('Whisper health check failed') from exc

    def transcribe(self, audio_path: str, prompt: str | None=None, *, participant_metadata: dict | None=None) -> TranscriptionResult:
        if not config.WHISPER_API_URL or not config.WHISPER_API_KEY:
            raise WhisperServiceUnavailable('Whisper service is not configured')
        import httpx
        path = Path(audio_path)
        recording_id = path.stem
        try:
            with path.open('rb') as audio:
                response = httpx.post(
                    f'{
                        config.WHISPER_API_URL
                    }/v1/transcriptions',
                     headers={
                        'X-API-Key': config.WHISPER_API_KEY,
                         'X-Recording-ID': recording_id
                    },
                     files={
                        'audio': (
                            path.name,
                             audio,
                             'application/octet-stream'
                        )
                    },
                     data={
                        'participant_metadata': json.dumps(_participant_context(participant_metadata), ensure_ascii=False),
                        'prompt': (
                            prompt or ''
                        )[
                            :config.WHISPER_MAX_HINT_CHARS
                        ]
                    },
                     timeout=httpx.Timeout(
                        config.WHISPER_TIMEOUT,
                         connect=min(
                            10,
                             config.WHISPER_TIMEOUT
                        )
                    )
                )
            if response.status_code >= 500:
                raise WhisperServiceUnavailable('Whisper service failed temporarily')
            response.raise_for_status()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise WhisperServiceUnavailable('Whisper service is offline or timed out') from exc
        except WhisperServiceUnavailable:
            raise
        except httpx.HTTPStatusError as exc:
            try:
                detail = exc.response.json().get('detail')
            except (ValueError, AttributeError):
                detail = None
            if exc.response.status_code == 422 and detail == 'empty_transcription_output':
                raise EmptyTranscriptionOutputError('The transcription service returned no usable speech.') from exc
            # Report field names and error types without echoing submitted data,
            # API keys, audio, or transcript text from a validation response.
            if isinstance(detail, list):
                fields = ', '.join('.'.join(str(part) for part in item.get('loc', [])) + ' (' + str(item.get('type', 'invalid')) + ')' for item in detail if isinstance(item, dict))
                if fields:
                    raise WhisperServiceError(f'Whisper request validation failed: {fields[:300]}') from exc
            raise WhisperServiceError(
                f'Whisper service rejected the request with status {
                    exc.response.status_code
                }'
            ) from exc
        try:
            payload = response.json()
            if payload.get('processing_status') != 'completed':
                raise ValueError('Remote job did not complete')
            if payload.get('recording_id') != recording_id:
                raise ValueError('Remote recording ID mismatch')
            segments = [
                TranscriptSegment(
                    speaker=str(item.get('speaker_id') or item.get('speaker') or 'UNKNOWN'),
                    speaker_id=str(item['speaker_id']) if item.get('speaker_id') is not None else None,
                    speaker_role=item.get('speaker_role'),
                    speaker_label=item.get('speaker_label'),
                    words=item.get('words') if isinstance(item.get('words'), list) else [],
                     text=str(
                        item.get(
                            'text'
                        ) or ''
                    ).strip(
                    ),
                     start=item.get(
                        'start'
                    ),
                     end=item.get(
                        'end'
                    ),
                     confidence=item.get(
                        'confidence'
                    ),
                     avg_logprob=item.get(
                        'avg_logprob'
                    ),
                     no_speech_probability=item.get(
                        'no_speech_probability'
                    )
                ) for item in payload.get(
                    'timestamps'
                ) or [
                ] if str(
                    item.get(
                        'text'
                    ) or ''
                ).strip(
                )
            ]
            transcript = str(payload.get('transcript') or '').strip()
            return TranscriptionResult(
                text=_turn_text(
                    segments,
                     transcript
                ),
                 provider=self.name,
                 model=str(
                    payload.get(
                        'model'
                    ) or self.model
                ),
                 segments=segments,
                 language=payload.get(
                    'language'
                ),
                 duration_seconds=max(
                    0,
                     round(
                        float(
                            payload[
                                'duration_seconds'
                            ]
                        )
                    )
                ) if payload.get(
                    'duration_seconds'
                ) is not None else None,
                 confidence=payload.get(
                    'confidence'
                )
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise WhisperServiceError('Whisper service returned an invalid response') from exc

class DeepgramTranscriptionProvider:
    """The supplied Deepgram adapter incorrectly called OpenAI."""
    name = 'deepgram'
    model = 'nova-2'

    def transcribe(self, audio_path: str, prompt: str | None=None) -> TranscriptionResult:
        raise TranscriptionPermanentError(
            'Restore the actual Deepgram adapter or configure another provider; the supplied adapter incorrectly called OpenAI with nova-2.'
        )

def _provider(name: str) -> TranscriptionProvider:
    name = str(name or '').strip().lower()
    if name == 'xai':
        return XAITranscriptionProvider()
    if name == 'openai':
        return OpenAITranscriptionProvider()
    if name == 'deepgram':
        return DeepgramTranscriptionProvider()
    if name in {'local_whisper', 'faster_whisper', 'whisper'}:
        return LocalWhisperTranscriptionProvider()
    if name in {'whisper_api', 'remote_whisper'}:
        return RemoteWhisperTranscriptionProvider()
    raise ValueError(
        "TRANSCRIPTION_PROVIDER must be 'whisper_api', 'local_whisper', 'openai', 'xai', or 'deepgram'."
    )

def _transcribe_with_context(provider, audio_path, prompt, metadata):
    if isinstance(provider, RemoteWhisperTranscriptionProvider):
        return provider.transcribe(audio_path, prompt=prompt, participant_metadata=metadata)
    return provider.transcribe(audio_path, prompt=prompt)


def transcribe_audio(
    audio_path: str,
    metadata: dict | None = None,
) -> TranscriptionResult:

    source: Path = Path(audio_path).expanduser().resolve()

    if not source.is_file():
        raise FileNotFoundError(f"Audio file not found: {source}")

    if source.stat().st_size == 0:
        raise ValueError(f"Audio file is empty: {source}")

    audio_path = str(source)
    prompt: str = build_transcription_prompt(metadata)

    primary = _provider(config.TRANSCRIPTION_PROVIDER)
    try:
        return _transcribe_with_context(primary, audio_path, prompt, metadata)
    except EmptyTranscriptionOutputError:
        # The audio-validation layer performs one normalized retry.
        raise
    except Exception as exc:
        print(
            f"Primary transcription provider '{
                primary.name
            }' failed: {
                type(
                    exc
                ).__name__
            }: {
                exc
            }",
             flush=True
        )
        fallback_name = 'local_whisper' if primary.name == 'xai' and getattr(
            config,
             'LOCAL_WHISPER_FALLBACK_ENABLED',
             False
        ) else config.TRANSCRIPTION_FALLBACK_PROVIDER
        fallback_enabled = config.ENABLE_TRANSCRIPTION_FALLBACK or (
            primary.name == 'xai' and getattr(
                config,
                 'LOCAL_WHISPER_FALLBACK_ENABLED',
                 False
            )
        )
        if not fallback_enabled:
            raise
        fallback = _provider(fallback_name)
        if fallback.name == primary.name:
            raise
        result = _transcribe_with_context(fallback, audio_path, prompt, metadata)
        result.fallback_used = True
        return result

