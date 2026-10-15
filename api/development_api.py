"""Authenticated development previews and approved SFTP downloads."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import math
import os
from typing import Any, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool

import config
from db import get_connection, update_ingestion_status, utc_now
from download_heartbeat import DownloadHeartbeat
from ingestion.sftp_connector import RemoteRecording, SFTPRecordingConnector
from token_cost_tracker import TokenCostTracker

Category = Literal['short', 'medium', 'long', 'continuous']


class DevelopmentDecision(BaseModel):
    quote: str = Field(min_length=1, max_length=16000)
    approved: StrictBool


def _settings() -> tuple[Decimal, int]:
    if config.QA_PROVIDER != 'ollama':
        raise HTTPException(503, 'Configure paid grading rates before using development mode with this QA provider.')
    local_transcription = config.TRANSCRIPTION_PROVIDER == 'local_whisper'
    if not local_transcription and (config.TRANSCRIPTION_PROVIDER != 'openai' or config.TRANSCRIPTION_MODEL != 'gpt-4o-transcribe'):
        raise HTTPException(503, 'This estimate is configured for OpenAI gpt-4o-transcribe and local Ollama grading.')
    try:
        rate = Decimal('0') if local_transcription else Decimal(os.getenv('DEV_TRANSCRIPTION_RATE_PER_MINUTE', '0.006'))
        continuous_tokens = int(os.getenv('DEV_CONTINUOUS_TOKEN_ESTIMATE', '1000'))
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(503, 'Invalid development cost configuration.') from exc
    if not rate.is_finite() or rate < 0 or continuous_tokens <= 0:
        raise HTTPException(503, 'Invalid development cost configuration.')
    return rate, continuous_tokens


def _duration(metadata: dict[str, Any]) -> float | None:
    raw = metadata.get('audio_duration_seconds')
    if raw is None:
        raw = metadata.get('duration_seconds')
    if raw is None:
        raw = metadata.get('duration')
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def _tokens(category: Category, seconds: float, continuous_tokens: int) -> int | None:
    minutes = seconds / 60.0
    if category == 'short':
        if 5 <= minutes <= 10:
            return 10
    elif category == 'medium':
        if 15 <= minutes < 30:
            return 100
    elif category == 'long':
        if 30 <= minutes <= 60:
            return 1000
    elif category == 'continuous':
        return continuous_tokens
    return None


def _secret() -> bytes:
    secret = config.QA_SESSION_SECRET
    if not secret:
        raise HTTPException(503, 'QA_SESSION_SECRET is required for development approvals.')
    return secret.encode()


def _sign(data: dict[str, Any]) -> str:
    payload = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    signature = hmac.new(_secret(), payload, hashlib.sha256).hexdigest()
    return payload.hex() + '.' + signature


def _verify(quote: str, viewer: str) -> dict[str, Any]:
    try:
        payload_hex, signature = quote.rsplit('.', 1)
        payload = bytes.fromhex(payload_hex)
        expected = hmac.new(_secret(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError('Invalid signature')
        data = json.loads(payload)
        if data['viewer'] != viewer or data['expires'] <= datetime.now(timezone.utc).timestamp():
            raise ValueError('Expired approval')
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise HTTPException(409, 'Preview expired or is invalid. Find the call again.') from exc
    return data


def create_development_router(require_access: Callable) -> APIRouter:
    router = APIRouter(prefix='/api/v1/development', tags=['development'])

    def authenticated(viewer: str = Depends(require_access)) -> str:
        if viewer == 'anonymous':
            raise HTTPException(403, 'Sign in to use development controls.')
        return viewer

    @router.get('/options')
    def options(viewer: str = Depends(authenticated)) -> dict:
        rate, continuous_tokens = _settings()
        return {
            'dialers': [{'value': key, 'label': server.get('name') or key} for key, server in config.DIALER_SERVERS.items()],
            'transcription_model': config.TRANSCRIPTION_MODEL,
            'grading_model': config.QA_MODEL,
            'transcription_rate_per_minute': str(rate),
            'continuous_token_estimate': continuous_tokens,
            'estimate_note': (
                'Local Whisper transcription and local grading have no external API charge. Local compute costs are excluded.'
                if config.TRANSCRIPTION_PROVIDER == 'local_whisper' else
                'Transcription estimate for one pass. Local grading has no external API token charge. Retries may increase cost.'
            ),
        }

    @router.get('/preview')
    def preview(
        dialer: str,
        category: Category = 'short',
        viewer: str = Depends(authenticated),
    ) -> dict:
        rate, continuous_tokens = _settings()
        server = config.DIALER_SERVERS.get(dialer)
        if server is None:
            raise HTTPException(400, 'Unknown dialer.')
        source = server.get('name') or dialer
        DownloadHeartbeat._recover_stale(config.INGESTION_WORKER_STALE_MINUTES)
        cutoff = int(datetime.now(timezone.utc).timestamp()) - config.SFTP_MIN_FILE_AGE_SECONDS
        conn = get_connection()
        try:
            # Use existing discovery metadata; never download during preview.
            rows = conn.execute(
                """SELECT r.* FROM IngestedRecordings r
                   LEFT JOIN DevelopmentCallDecisions d
                     ON d.ingestion_id=r.ingestion_id AND d.category=?
                   WHERE r.source=?
                     AND r.status IN ('discovered', 'download_failed')
                     AND r.processing_token IS NULL
                     AND r.stable_observations >= 2
                     AND r.remote_modified_at <= ?
                     AND COALESCE(r.download_attempts, 0) < ?
                     AND COALESCE(d.decision, '') <> 'declined'
                   ORDER BY r.discovered_at, r.ingestion_id""",
                (category, source, cutoff, config.SFTP_MAX_ATTEMPTS),
            )
            candidate = None
            missing_duration = 0
            for row in rows:
                if candidate is None:
                    try:
                        metadata = json.loads(row['metadata_json'] or '{}')
                    except (TypeError, ValueError):
                        metadata = {}
                    if not isinstance(metadata, dict):
                        metadata = {}
                    seconds = _duration(metadata)
                    if seconds is None:
                        missing_duration += 1
                    else:
                        count = _tokens(category, seconds, continuous_tokens)
                        if count is not None:
                            cost = TokenCostTracker()._get_estimated_transcription_cost(Decimal(str(seconds)), rate)
                            data = {
                                'viewer': viewer, 'ingestion_id': row['ingestion_id'],
                                'dialer': dialer, 'source': source, 'category': category,
                                'remote_path': row['remote_path'], 'filename': row['filename'],
                                'remote_size': row['remote_size'], 'remote_modified_at': row['remote_modified_at'],
                                'duration_seconds': seconds, 'estimated_cost': str(cost),
                                'rate': str(rate), 'transcription_model': config.TRANSCRIPTION_MODEL,
                                'transcription_provider': config.TRANSCRIPTION_PROVIDER,
                                'grading_model': config.QA_MODEL,
                                'expires': (datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp(),
                            }
                            candidate = {
                                'ingestion_id': row['ingestion_id'], 'filename': row['filename'],
                                'duration_seconds': seconds, 'estimated_cost': str(cost),
                                'estimated_grading_tokens': count, 'quote': _sign(data),
                            }
            conn.commit()
            return {'candidate': candidate, 'missing_duration': missing_duration,
                    'message': 'No eligible call was found. Discovery must first provide duration metadata.' if candidate is None else ''}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @router.post('/decision')
    def decision(request: DevelopmentDecision, viewer: str = Depends(authenticated)) -> dict:
        data = _verify(request.quote, viewer)
        rate, _ = _settings()
        if str(rate) != data['rate'] or config.TRANSCRIPTION_PROVIDER != data.get('transcription_provider') or config.TRANSCRIPTION_MODEL != data['transcription_model'] or config.QA_MODEL != data['grading_model']:
            raise HTTPException(409, 'Model or rates changed. Refresh the preview.')
        conn = get_connection()
        token = None
        try:
            row = conn.execute('SELECT * FROM IngestedRecordings WHERE ingestion_id=?', (data['ingestion_id'],)).fetchone()
            is_same_recording = (
                row is not None and row['source'] == data['source']
                and row['remote_path'] == data['remote_path']
                and row['remote_size'] == data['remote_size']
                and row['remote_modified_at'] == data['remote_modified_at']
                and row['status'] in {'discovered', 'download_failed'}
                and row['processing_token'] is None
            )
            if is_same_recording:
                try:
                    current_metadata = json.loads(row['metadata_json'] or '{}')
                except (TypeError, ValueError):
                    current_metadata = {}
                is_same_recording = (
                    isinstance(current_metadata, dict)
                    and _duration(current_metadata) == data['duration_seconds']
                )
            if not is_same_recording:
                raise HTTPException(409, 'Recording changed or another worker claimed it. Refresh the preview.')
            decision_value = 'approved' if request.approved else 'declined'
            conn.execute(
                """INSERT INTO DevelopmentCallDecisions
                   (ingestion_id, category, decision, estimated_cost, decided_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(ingestion_id, category) DO UPDATE SET
                     decision=excluded.decision, estimated_cost=excluded.estimated_cost,
                     decided_at=excluded.decided_at""",
                (data['ingestion_id'], data['category'], decision_value, data['estimated_cost'], utc_now()),
            )
            if request.approved:
                candidate_token = uuid4().hex
                cursor = conn.execute(
                    """UPDATE IngestedRecordings SET status='downloading', processing_token=?,
                       download_attempts=COALESCE(download_attempts,0)+1,
                       attempts=COALESCE(attempts,0)+1, last_error=NULL, updated_at=?
                       WHERE ingestion_id=? AND source=?
                         AND status IN ('discovered','download_failed')
                         AND processing_token IS NULL AND remote_size=? AND remote_modified_at=?
                         AND COALESCE(download_attempts,0) < ?""",
                    (candidate_token, utc_now(), data['ingestion_id'], data['source'],
                     data['remote_size'], data['remote_modified_at'], config.SFTP_MAX_ATTEMPTS),
                )
                if cursor.rowcount != 1:
                    raise HTTPException(409, 'Recording is already claimed or has exhausted attempts.')
                token = candidate_token
            conn.commit()
            if request.approved:
                remote = RemoteRecording(data['remote_path'], data['filename'], data['remote_size'], data['remote_modified_at'])
                with DownloadHeartbeat(data['ingestion_id'], token, config.INGESTION_WORKER_STALE_MINUTES) as heartbeat:
                    with SFTPRecordingConnector(data['dialer']) as connector:
                        path, checksum = connector._download_recording(remote, data['ingestion_id'])
                    if heartbeat.is_ownership_lost.is_set():
                        raise RuntimeError('Download ownership was lost.')
                    if not update_ingestion_status(conn, data['ingestion_id'], 'queued',
                            checksum=checksum, local_path=str(path), processing_token=token):
                        raise RuntimeError('Download ownership expired before queuing.')
                return {'status': 'queued', 'ingestion_id': data['ingestion_id'], 'message': 'Approved recording downloaded and queued for transcription and grading.'}
            return {'status': 'declined', 'ingestion_id': data['ingestion_id'], 'message': 'Declined. This call will not be offered again in this category.'}
        except Exception as exc:
            conn.rollback()
            if token is not None:
                update_ingestion_status(conn, data['ingestion_id'], 'download_failed',
                    error=f'{type(exc).__name__}: {exc}'[:1000], processing_token=token)
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(503, 'Download failed; inspect the recording error before retrying.') from exc
        finally:
            conn.close()

    @router.get('/costs')
    def costs(call_id: str | None = None, reporting_date: date | None = None,
              viewer: str = Depends(authenticated)) -> dict:
        tracker = TokenCostTracker()
        day = reporting_date or datetime.now(tracker._timezone).date()
        conn = get_connection()
        try:
            count = conn.execute('SELECT COUNT(*) AS count FROM TokenCostRecords').fetchone()['count']
            conn.commit()
        finally:
            conn.close()
        return {'reporting_date': day.isoformat(), 'timezone': 'America/Phoenix',
                'recorded_daily_cost': str(tracker._get_daily_cost(day)),
                'recorded_call_cost': str(tracker._get_call_cost(call_id)) if call_id else None,
                'usage_records': count, 'note': 'Recorded usage only. A zero total does not prove no API charges occurred.'}

    return router
