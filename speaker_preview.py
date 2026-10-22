"""Local pyannote previews. No production transcript or grade writes."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import subprocess
import sys
from pathlib import Path

import httpx
from fastapi import HTTPException
from transcript_segments import canonicalize_segments


class SpeakerPreviews:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.active = False
        self.root = Path(os.getenv('SPEAKER_PREVIEW_DIR', '/run/transfer-state/speakers'))

    def path(self, evaluation_id):
        return self.root / f'{int(evaluation_id)}.json'

    def status(self, evaluation_id):
        state = self.root / f'{int(evaluation_id)}.status.json'
        if state.exists():
            return json.loads(state.read_text())
        with self.lock:
            job = self.jobs.get(evaluation_id)
        if job:
            return dict(job)
        if self.path(evaluation_id).exists():
            return {'status': 'completed'}
        return {'status': 'not_started'}

    def load(self, evaluation_id, fallback):
        path = self.path(evaluation_id)
        if path.exists():
            data = json.loads(path.read_text())
            return data['text'], data['metadata']
        return fallback(evaluation_id)

    def start(self, evaluation_id, fallback):
        fallback(evaluation_id)  # Require an existing XFER call and transcript.
        # Separate the CPU job from Uvicorn's reloadable API process.
        if os.getenv('SPEAKER_PREVIEW_BACKGROUND_PROCESS') == 'true':
            import fcntl
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            lockfile = (self.root / 'processing.lock').open('a')
            try:
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lockfile.close()
                if self.status(evaluation_id).get('status') == 'processing':
                    return self.status(evaluation_id)
                raise HTTPException(409, 'Speaker identification is running for another call. Try again when it finishes.')
            if self.path(evaluation_id).exists():
                lockfile.close()
                return {'status': 'completed'}
            self.write_status(evaluation_id, {'status': 'processing'})
            try:
                subprocess.Popen([sys.executable, '-m', 'speaker_preview', str(evaluation_id)],
                    pass_fds=(lockfile.fileno(),), start_new_session=True)
            except Exception:
                self.write_status(evaluation_id, {'status': 'failed', 'message': 'Unable to start speaker identification. Try again.'})
                raise
            finally:
                lockfile.close()
            return {'status': 'processing'}
        with self.lock:
            if self.jobs.get(evaluation_id, {}).get('status') == 'processing':
                return dict(self.jobs[evaluation_id])
            if self.active:
                raise HTTPException(409, 'Speaker identification is already running for another call. Try again when it finishes.')
            if self.path(evaluation_id).exists():
                return {'status': 'completed'}
            self.active = True
            self.jobs[evaluation_id] = {'status': 'processing'}
        threading.Thread(target=self.run, args=(evaluation_id, fallback), daemon=True).start()
        return {'status': 'processing'}

    def write_status(self, evaluation_id, value):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.root / f'{int(evaluation_id)}.status.json'
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(value))
        temporary.chmod(0o600)
        temporary.replace(path)

    def run(self, evaluation_id, fallback):
        from db import get_connection
        import config
        try:
            _, metadata = fallback(evaluation_id)
            conn = get_connection()
            try:
                rows = conn.execute('''SELECT r.*,m.segment_order FROM CallGroupRecordings m
                    JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id
                    WHERE m.call_group_id=? ORDER BY m.segment_order,r.ingestion_id''',
                    (metadata['call_group_id'],)).fetchall()
                records = [r.as_dict() if hasattr(r, 'as_dict') else dict(r) for r in rows]
            finally:
                conn.close()
            if not records:
                raise ValueError('No recordings are available for this call.')
            url = os.getenv('WHISPER_API_URL', getattr(config, 'WHISPER_API_URL', '')).rstrip('/')
            key = os.getenv('WHISPER_API_KEY', getattr(config, 'WHISPER_API_KEY', ''))
            if not url or not key:
                raise ValueError('The local pyannote service is not configured.')
            sections, combined, provenance, offset = [], [], [], 0.0
            audio_root = Path(config.INGEST_DIR).resolve()
            with httpx.Client(timeout=1800) as client:
                health = client.get(url + '/health', headers={'X-API-Key': key})
                health.raise_for_status()
                if health.json().get('backend') != 'whisperx' or not health.json().get('ready'):
                    raise ValueError('The local WhisperX/pyannote service is not ready.')
                for record in records:
                    path = Path(record['local_path'] or '').resolve()
                    if audio_root not in path.parents:
                        path = (audio_root / Path(record['local_path'] or '').name).resolve()
                    if audio_root not in path.parents or not path.is_file():
                        raise ValueError('A recording is unavailable in the audio store.')
                    source = json.loads(record.get('metadata_json') or '{}')
                    participant = {k: source[k] for k in ('agent_name','agent_username','metadata_agent_name','agent_correlation_status','transfer_status','lead_first_name','lead_last_name','customer_name') if source.get(k)}
                    digest = hashlib.sha256()
                    with path.open('rb') as audio:
                        for block in iter(lambda: audio.read(1024 * 1024), b''):
                            digest.update(block)
                        audio.seek(0)
                        response = client.post(url + '/v1/transcriptions',
                            headers={'X-API-Key': key, 'X-Recording-ID': str(record['ingestion_id'])},
                            files={'audio': (record['filename'], audio, 'application/octet-stream')},
                            data={'participant_metadata': json.dumps(participant)})
                    response.raise_for_status()
                    result = response.json()
                    if result.get('processing_status') != 'completed' or str(result.get('recording_id')) != str(record['ingestion_id']):
                        raise ValueError('The local speaker response did not match this recording.')
                    from speaker_roles import bind_customer_identity, recover_source_named_roles
                    result = recover_source_named_roles(result, participant)
                    result = bind_customer_identity(result, participant)
                    from context_speaker_roles import infer_context_roles
                    result = infer_context_roles(result, participant)
                    segments = canonicalize_segments(result.get('timestamps', []))
                    duration = result.get('duration_seconds')
                    if not segments or not isinstance(duration, (int,float)) or duration <= 0:
                        raise ValueError('The local service returned no usable timestamped speaker transcript.')
                    for segment in segments:
                        combined.append(dict(segment, start=offset+segment['start_seconds'], end=offset+segment['end_seconds'],
                            ingestion_id=record['ingestion_id'], recording_start_seconds=segment['start_seconds'], speaker=segment['speaker_label']))
                        sections.append(f"[{offset+segment['start_seconds']:.2f}s] {segment['speaker_label']}: {segment['text']}")
                    provenance.append({'ingestion_id': record['ingestion_id'], 'audio_sha256': digest.hexdigest(),
                        'speaker_attribution': result.get('speaker_attribution'), 'model': result.get('model')})
                    offset += duration
            metadata.update(timestamp_segments=combined, combined_timeline_seconds=offset,
                audio_duration_seconds=offset, speaker_preview=True)
            data = {'text': '\n'.join(sections), 'metadata': metadata, 'provenance': provenance}
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporary = self.path(evaluation_id).with_suffix('.tmp')
            temporary.write_text(json.dumps(data))
            temporary.chmod(0o600)
            temporary.replace(self.path(evaluation_id))
            self.jobs[evaluation_id] = {'status': 'completed'}
            self.write_status(evaluation_id, self.jobs[evaluation_id])
        except Exception as exc:
            import logging
            logging.getLogger(__name__).error('Speaker preview failed for %s: %s', evaluation_id, type(exc).__name__)
            self.jobs[evaluation_id] = {'status': 'failed', 'message': 'Local speaker identification failed. Check the pyannote service and try again.'}
            self.write_status(evaluation_id, self.jobs[evaluation_id])
        finally:
            with self.lock:
                self.active = False


if __name__ == '__main__':
    from api.transfer_workspace import load_transfer
    SpeakerPreviews().run(int(sys.argv[1]), load_transfer)
