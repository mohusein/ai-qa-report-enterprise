"""Authenticated, stateless Faster-Whisper HTTP worker."""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

logging.basicConfig(
    level=os.getenv("WHISPER_LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("whisper-service")

MODEL_NAME = os.getenv("WHISPER_MODEL", "small.en").strip()
DEVICE = os.getenv("WHISPER_DEVICE", "cuda").strip()
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "float16").strip()
API_KEY = os.getenv("WHISPER_API_KEY", "")
MODEL_DIR = os.getenv("WHISPER_MODEL_DIR", "/models").strip()
TEMP_DIR = os.getenv("WHISPER_TEMP_DIR", "/tmp/whisper-jobs").strip()
MAX_AUDIO_BYTES = int(os.getenv("WHISPER_MAX_AUDIO_MB", "1024")) * 1024 * 1024
RECORDING_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
BEAM_SIZE = max(1, int(os.getenv("WHISPER_BEAM_SIZE", "5")))
VAD_MIN_SILENCE_MS = max(0, int(os.getenv("WHISPER_VAD_MIN_SILENCE_MS", "500")))
MAX_HINT_CHARS = max(100, int(os.getenv("WHISPER_MAX_HINT_CHARS", "800")))


class SegmentResponse(BaseModel):
    id: int
    start: float
    end: float
    text: str
    avg_logprob: float | None = None
    confidence: float | None = None
    no_speech_probability: float | None = None
    speaker: str | None = None
    speaker_id: str | None = None
    speaker_role: str | None = None
    speaker_label: str | None = None


class TranscriptionResponse(BaseModel):
    recording_id: str
    processing_status: str
    model: str
    device: str
    compute_type: str
    language: str | None
    duration_seconds: float | None
    confidence: float | None
    transcript: str
    timestamps: list[SegmentResponse]


app = FastAPI(title="Private Faster-Whisper Worker", version="1.0.0")
_model = None
_model_lock = threading.Lock()
_job_locks: dict[str, threading.Lock] = {}
_job_locks_guard = threading.Lock()
_cache: OrderedDict[tuple[str, str], TranscriptionResponse] = OrderedDict()
_cache_guard = threading.Lock()


def require_api_key(x_api_key: str = Header(default="")) -> None:
    import secrets

    if not API_KEY:
        raise HTTPException(status_code=503, detail="Whisper API authentication is not configured")
    if not x_api_key or not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")


def get_model():
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            log.info("loading model=%s device=%s compute_type=%s", MODEL_NAME, DEVICE, COMPUTE_TYPE)
            _model = WhisperModel(
                MODEL_NAME,
                device=DEVICE,
                compute_type=COMPUTE_TYPE,
                download_root=MODEL_DIR,
            )
            log.info("model ready")
    return _model


def _job_lock(recording_id: str) -> threading.Lock:
    with _job_locks_guard:
        return _job_locks.setdefault(recording_id, threading.Lock())


def _confidence(avg_logprob) -> float | None:
    if avg_logprob is None:
        return None
    return max(0.0, min(1.0, math.exp(float(avg_logprob))))


@app.on_event("startup")
def startup() -> None:
    Path(TEMP_DIR).mkdir(parents=True, exist_ok=True)
    get_model()


@app.get("/health", dependencies=[Depends(require_api_key)])
def health():
    return {
        "status": "ok",
        "model_loaded": _model is not None,
        "model": MODEL_NAME,
        "device": DEVICE,
        "compute_type": COMPUTE_TYPE,
    }


@app.post(
    "/v1/transcriptions",
    response_model=TranscriptionResponse,
    dependencies=[Depends(require_api_key)],
)
def transcribe(
    audio: UploadFile,
    x_recording_id: str = Header(alias="X-Recording-ID"),
    prompt: str = Form(default=""),
):
    if not RECORDING_ID_PATTERN.fullmatch(x_recording_id or ""):
        raise HTTPException(status_code=400, detail="Invalid recording ID")
    suffix = Path(audio.filename or "audio.wav").suffix.lower()
    if suffix not in {".mp3", ".wav", ".m4a", ".flac", ".ogg"}:
        suffix = ".audio"

    with _job_lock(x_recording_id):
        digest = hashlib.sha256()
        size = 0
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", suffix=suffix, prefix=f"{x_recording_id}-",
                dir=TEMP_DIR, delete=False,
            ) as target:
                temp_path = Path(target.name)
                while chunk := audio.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise HTTPException(status_code=413, detail="Audio exceeds service limit")
                    digest.update(chunk)
                    target.write(chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail="Audio file is empty")

            cache_key = (x_recording_id, digest.hexdigest())
            with _cache_guard:
                cached = _cache.get(cache_key)
                if cached:
                    _cache.move_to_end(cache_key)
                    log.info("duplicate request served from cache recording_id=%s", x_recording_id)
                    return cached

            log.info("transcription started recording_id=%s bytes=%d", x_recording_id, size)
            raw_segments, info = get_model().transcribe(
                str(temp_path),
                language=os.getenv("WHISPER_LANGUAGE", "en") or None,
                beam_size=BEAM_SIZE,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": VAD_MIN_SILENCE_MS},
                condition_on_previous_text=False,
                initial_prompt=prompt[:MAX_HINT_CHARS] or None,
            )
            timestamps = []
            weighted_confidence = 0.0
            weighted_duration = 0.0
            for index, segment in enumerate(raw_segments):
                confidence = _confidence(getattr(segment, "avg_logprob", None))
                duration = max(0.0, float(segment.end) - float(segment.start))
                if confidence is not None and duration:
                    weighted_confidence += confidence * duration
                    weighted_duration += duration
                timestamps.append(SegmentResponse(
                    id=index,
                    start=float(segment.start),
                    end=float(segment.end),
                    text=str(segment.text or "").strip(),
                    avg_logprob=getattr(segment, "avg_logprob", None),
                    confidence=confidence,
                    no_speech_probability=getattr(segment, "no_speech_prob", None),
                ))
            result = TranscriptionResponse(
                recording_id=x_recording_id,
                processing_status="completed",
                model=MODEL_NAME,
                device=DEVICE,
                compute_type=COMPUTE_TYPE,
                language=getattr(info, "language", None),
                duration_seconds=getattr(info, "duration", None),
                confidence=(weighted_confidence / weighted_duration if weighted_duration else None),
                transcript=" ".join(item.text for item in timestamps if item.text).strip(),
                timestamps=timestamps,
            )
            with _cache_guard:
                _cache[cache_key] = result
                _cache.move_to_end(cache_key)
                while len(_cache) > 32:
                    _cache.popitem(last=False)
            log.info("transcription completed recording_id=%s segments=%d", x_recording_id, len(timestamps))
            return result
        except HTTPException:
            raise
        except Exception as exc:
            log.exception("transcription failed recording_id=%s error_type=%s", x_recording_id, type(exc).__name__)
            raise HTTPException(status_code=500, detail="Transcription failed") from exc
        finally:
            audio.file.close()
            if temp_path:
                temp_path.unlink(missing_ok=True)
