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
from db import get_connection, utc_now
from download_heartbeat import DownloadHeartbeat
from api.development_download import RemoteRecording, SFTPRecordingConnector, update_ingestion_status
from token_cost_tracker import TokenCostTracker

Category = Literal['short', 'medium', 'long', 'continuous']


def _development_dialers() -> dict:
    return {key: server for key, server in config.DIALER_SERVERS.items()
            if key.casefold() in {'blue vici', 'vicidial_blue', 'blue'}
            or str(server.get('name', '')).casefold() in {'blue vici', 'vicidial_blue'}}


def _recording_sources(dialer: str, server: dict) -> list[str]:
    # SFTP uses the display/source name; the VICIdial connector uses its canonical ID.
    return list(dict.fromkeys([server.get('name') or dialer, 'vicidial_blue']))


def _transcript_token_rate() -> float:
    try:
        rate = float(os.getenv('DEV_TRANSCRIPT_TOKENS_PER_MINUTE', '200'))
    except ValueError as exc:
        raise HTTPException(503, 'Invalid transcript token estimate configuration.') from exc
    if not math.isfinite(rate) or rate <= 0:
        raise HTTPException(503, 'Invalid transcript token estimate configuration.')
    return rate


def _grading_estimate_settings() -> dict:
    # Standard pricing verified against official model documentation, 2026-10-20.
    documented = config.QA_PROVIDER == 'openai' and config.QA_MODEL in {
        'gpt-5.4-mini', 'gpt-5.4-mini-2026-03-17'}
    local = config.QA_PROVIDER == 'ollama'
    try:
        input_raw = os.getenv('QA_UNCACHED_INPUT_RATE_PER_MILLION', '0' if local else '0.75' if documented else '')
        output_raw = os.getenv('QA_OUTPUT_RATE_PER_MILLION', '0' if local else '4.50' if documented else '')
        cached_raw = os.getenv('QA_CACHED_INPUT_RATE_PER_MILLION', '0' if local else '0.075' if documented else '')
        input_rate = Decimal(input_raw) if input_raw else None
        output_rate = Decimal(output_raw) if output_raw else None
        cached_rate = Decimal(cached_raw) if cached_raw else None
        prompt_tokens = int(os.getenv('DEV_GRADING_PROMPT_TOKEN_ESTIMATE', '2000'))
        output_tokens = int(os.getenv('DEV_GRADING_OUTPUT_TOKEN_ESTIMATE', '1000'))
        if prompt_tokens < 0 or output_tokens < 0 or any(
            value is not None and (not value.is_finite() or value < 0) for value in [input_rate, output_rate, cached_rate]
        ):
            raise ValueError('Invalid estimate settings')
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(503, 'Invalid grading cost estimate configuration.') from exc
    return {'input_rate': str(input_rate) if input_rate is not None else None,
            'cached_input_rate': str(cached_rate) if cached_rate is not None else None,
            'output_rate': str(output_rate) if output_rate is not None else None,
            'prompt_tokens_per_call': prompt_tokens, 'output_tokens_per_call': output_tokens,
            'pricing_url': 'https://developers.openai.com/api/docs/models/gpt-5.4-mini' if documented else None}


def _call_estimate(seconds: float, transcript_tokens: int, settings: dict | None = None) -> dict:
    settings = settings or _grading_estimate_settings()
    transcription_rate, _ = _settings()
    transcription = Decimal(str(seconds)) / 60 * transcription_rate
    input_tokens = transcript_tokens + settings['prompt_tokens_per_call']
    output_tokens = settings['output_tokens_per_call']
    grading = None if settings['input_rate'] is None or settings['output_rate'] is None else (
        Decimal(input_tokens) * Decimal(settings['input_rate'])
        + Decimal(output_tokens) * Decimal(settings['output_rate'])) / 1000000
    return {'estimated_input_tokens': input_tokens, 'estimated_output_tokens': output_tokens,
            'estimated_transcription_cost': str(transcription),
            'estimated_grading_cost': str(grading) if grading is not None else None,
            'estimated_total_cost': str(transcription + grading) if grading is not None else None}


def _budget_projection(estimate: dict, balance: Decimal) -> list[dict]:
    """Use unrounded Decimal costs; capacity is rounded down to whole calls."""
    projections = []
    for bucket in estimate['categories']:
        count = bucket['recordings']
        minutes = {'short': 7.5, 'medium': 22.5, 'long': 45}[bucket['category']]
        costs = bucket if count else _call_estimate(minutes * 60, math.ceil(minutes * _transcript_token_rate()))
        divisor = count or 1
        row = {'category': bucket['category'], 'sample_calls': count,
               'estimate_basis': 'inventory_average' if count else 'duration_example',
               'example_minutes': minutes if not count else None}
        for label, key in [('transcription', 'estimated_transcription_cost'), ('grading', 'estimated_grading_cost'), ('total', 'estimated_total_cost')]:
            raw = costs.get(key)
            cost = Decimal(raw) / divisor if raw is not None else None
            row[f'{label}_cost_per_call'] = str(cost) if cost is not None else None
            row[f'{label}_calls_affordable'] = int(balance * divisor // Decimal(raw)) if cost is not None and cost > 0 else None
            row[f'{label}_zero_api_cost'] = cost == 0 if cost is not None else False
        projections.append(row)
    return projections


def _measured_grading(balance: Decimal) -> dict:
    """Historical charges for the configured provider/model, including repeat requests."""
    conn = get_connection()
    try:
        rows = conn.execute(
            'SELECT call_id, request_cost, uncached_input_tokens, cached_input_tokens, output_tokens '
            'FROM TokenCostRecords WHERE provider = ? AND model = ?',
            (config.QA_PROVIDER, config.QA_MODEL),
        ).fetchall()
    finally:
        conn.close()
    calls = len({str(row['call_id']) for row in rows})
    cost = sum((Decimal(str(row['request_cost'])) for row in rows), Decimal('0'))
    average = cost / calls if calls else None
    return {'calls': calls, 'requests': len(rows), 'cost': str(cost) if rows else None,
            'cost_per_call': str(average) if average is not None else None,
            'calls_affordable': int(balance * calls // cost) if cost > 0 else None,
            'zero_api_cost': average == 0 if average is not None else False,
            **{key: sum(row[key] for row in rows) for key in
               ['uncached_input_tokens', 'cached_input_tokens', 'output_tokens']}}


def _transcription_estimate() -> dict:
    rate = _transcript_token_rate()
    sources = list({source for key, server in _development_dialers().items()
                    for source in _recording_sources(key, server)})
    result = {'recordings': 0, 'estimated_recordings': 0, 'missing_estimates': 0,
              'estimated_tokens': 0, 'pending_recordings': 0, 'pending_estimated_tokens': 0,
              'pending_missing_estimates': 0, 'tokens_per_minute': rate,
              'uncategorized_recordings': 0,
              'categories': [{'category': category, 'recordings': 0, 'estimated_tokens': 0,
                              'estimated_input_tokens': 0, 'estimated_output_tokens': 0,
                              'estimated_transcription_cost': '0', 'estimated_grading_cost': '0',
                              'estimated_total_cost': '0'} for category in ['short', 'medium', 'long']]}
    grading_settings = _grading_estimate_settings()
    if not sources:
        return result
    conn = get_connection()
    try:
        rows = conn.execute(
            'SELECT metadata_json, LENGTH(COALESCE(transcription_text, \'\')) AS transcript_characters '
            'FROM IngestedRecordings WHERE source IN (' + ','.join('?' for _ in sources) + ')',
            tuple(sources),
        )
        for row in rows:
            result['recordings'] += 1
            characters = row['transcript_characters'] or 0
            pending = characters == 0
            if pending:
                result['pending_recordings'] += 1
            try:
                metadata = json.loads(row['metadata_json'] or '{}')
            except (ValueError, TypeError):
                metadata = {}
            seconds = _duration(metadata) if isinstance(metadata, dict) else None
            tokens = math.ceil(characters / 4) if characters else (
                math.ceil(seconds / 60 * rate) if seconds is not None else None)
            bucket = next((item for item in result['categories']
                           if seconds is not None and _tokens(item['category'], seconds, 1000) is not None), None)
            if bucket is None:
                result['uncategorized_recordings'] += 1
            else:
                call = _call_estimate(seconds, tokens, grading_settings)
                bucket['recordings'] += 1
                bucket['estimated_tokens'] += tokens
                for key in ['estimated_input_tokens', 'estimated_output_tokens']:
                    bucket[key] += call[key]
                for key in ['estimated_transcription_cost', 'estimated_grading_cost', 'estimated_total_cost']:
                    bucket[key] = str(Decimal(bucket[key]) + Decimal(call[key])) if bucket[key] is not None and call[key] is not None else None
            if tokens is None:
                result['missing_estimates'] += 1
                if pending:
                    result['pending_missing_estimates'] += 1
            else:
                result['estimated_recordings'] += 1
                result['estimated_tokens'] += tokens
                if pending:
                    result['pending_estimated_tokens'] += tokens
        conn.commit()
    finally:
        conn.close()
    return result


class DevelopmentDecision(BaseModel):
    quote: str = Field(min_length=1, max_length=16000)
    approved: StrictBool


def _settings() -> tuple[Decimal, int]:
    local_transcription = config.TRANSCRIPTION_PROVIDER in {'local_whisper', 'whisper_api'}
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

    @router.get('/budget')
    def budget(balance: str = Query(..., max_length=30), viewer: str = Depends(authenticated)) -> dict:
        try:
            amount = Decimal(balance)
            if not amount.is_finite() or amount < 0 or amount > Decimal('1000000000'):
                raise ValueError('Invalid balance')
        except (ValueError, ArithmeticError) as exc:
            raise HTTPException(400, 'Enter a finite USD balance between 0 and 1,000,000,000.') from exc
        return {'balance': str(amount), 'balance_source': 'user_entered',
                'categories': _budget_projection(_transcription_estimate(), amount),
                'measured_grading': _measured_grading(amount)}

    @router.get('/options')
    def options(viewer: str = Depends(authenticated)) -> dict:
        rate, continuous_tokens = _settings()
        return {
            'dialers': [{'value': key, 'label': server.get('name') or key} for key, server in _development_dialers().items()],
            'transcription_estimate': _transcription_estimate(),
            'grading_estimate_settings': _grading_estimate_settings(),
            'transcription_estimate_note': 'Approximate transcript text tokens: existing transcript characters / 4, or duration × tokens/minute when no transcript exists. This is not measured Whisper audio-token usage or an account quota. Unknown recordings are excluded from totals.',
            'transcription_model': config.TRANSCRIPTION_MODEL,
            'grading_model': config.QA_MODEL,
            'grading_provider': config.QA_PROVIDER,
            'transcription_rate_per_minute': str(rate),
            'continuous_token_estimate': continuous_tokens,
            'estimate_note': (
                'Transcription and grading estimates are shown separately; compute costs and retries are excluded. '
                + ('Local grading has no external API charge.' if config.QA_PROVIDER == 'ollama' else
                   'The total includes the estimated paid grading charge. Approving a call also authorizes that grading charge.')
            ),
        }

    @router.get('/preview')
    def preview(
        dialer: str,
        category: Category = 'short',
        viewer: str = Depends(authenticated),
    ) -> dict:
        rate, continuous_tokens = _settings()
        server = _development_dialers().get(dialer)
        if server is None:
            raise HTTPException(400, 'Unknown dialer.')
        sources = _recording_sources(dialer, server)
        DownloadHeartbeat._recover_stale(config.INGESTION_WORKER_STALE_MINUTES)
        cutoff = int(datetime.now(timezone.utc).timestamp()) - config.SFTP_MIN_FILE_AGE_SECONDS
        conn = get_connection()
        try:
            # Use existing discovery metadata; never download during preview.
            rows = conn.execute(
                """SELECT r.* FROM IngestedRecordings r
                   LEFT JOIN DevelopmentCallDecisions d
                     ON d.ingestion_id=r.ingestion_id AND d.category=?
                   WHERE r.source IN (""" + ','.join('?' for _ in sources) + """)
                     AND r.status IN ('discovered', 'download_failed')
                     AND r.processing_token IS NULL
                     AND r.stable_observations >= 2
                     AND r.remote_modified_at <= ?
                     AND COALESCE(r.download_attempts, 0) < ?
                     AND COALESCE(d.decision, '') <> 'declined'
                   ORDER BY r.discovered_at, r.ingestion_id""",
                (category, *sources, cutoff, config.SFTP_MAX_ATTEMPTS),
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
                                'dialer': dialer, 'source': row['source'], 'category': category,
                                'remote_path': row['remote_path'], 'filename': row['filename'],
                                'remote_size': row['remote_size'], 'remote_modified_at': row['remote_modified_at'],
                                'duration_seconds': seconds, 'estimated_cost': str(cost),
                                'rate': str(rate), 'transcription_model': config.TRANSCRIPTION_MODEL,
                                'transcription_provider': config.TRANSCRIPTION_PROVIDER,
                                'grading_model': config.QA_MODEL,
                                'grading_provider': config.QA_PROVIDER,
                                'grading_estimate_settings': _grading_estimate_settings(),
                                'expires': (datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp(),
                            }
                            candidate = {
                                'ingestion_id': row['ingestion_id'], 'filename': row['filename'],
                                'duration_seconds': seconds, 'estimated_cost': str(cost),
                                'estimated_grading_tokens': count, 'quote': _sign(data),
                                'estimated_transcript_tokens': math.ceil(seconds / 60 * _transcript_token_rate()),
                                **_call_estimate(seconds, math.ceil(seconds / 60 * _transcript_token_rate())),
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
        if data.get('dialer') not in _development_dialers():
            raise HTTPException(400, 'This dialer is not enabled for development mode.')
        if data.get('grading_estimate_settings') != _grading_estimate_settings():
            raise HTTPException(409, 'Grading estimate settings changed. Refresh the preview.')
        rate, _ = _settings()
        if str(rate) != data['rate'] or config.TRANSCRIPTION_PROVIDER != data.get('transcription_provider') or config.TRANSCRIPTION_MODEL != data['transcription_model'] or config.QA_MODEL != data['grading_model'] or config.QA_PROVIDER != data.get('grading_provider'):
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
