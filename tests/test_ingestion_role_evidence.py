import copy
import json
import httpx
import transcription
from transcript_segments import canonicalize_segments


def test_normal_ingestion_keeps_context_evidence_without_authorizing_roles(tmp_path, monkeypatch):
    audio = tmp_path / 'roles.mp3'; audio.write_bytes(b'synthetic')
    monkeypatch.setattr(transcription.config, 'WHISPER_API_URL', 'http://worker:8001')
    monkeypatch.setattr(transcription.config, 'WHISPER_API_KEY', 'synthetic')
    payload = dict(recording_id='roles', processing_status='completed', duration_seconds=12,
        speaker_attribution={'status': 'partial'}, timestamps=[
            dict(start=0, end=4, speaker_id='a', speaker_role='agent', text='My name is Jordan with Example Group on a recorded line.'),
            dict(start=5, end=7, speaker_id='a', speaker_role='agent', text='How much credit card debt do you have?'),
            dict(start=8, end=9, speaker_id='b', speaker_role='unknown', text='About 30 thousand.'),
        ])
    before = copy.deepcopy(payload)
    monkeypatch.setattr(httpx, 'post', lambda url, **kw: httpx.Response(
        200, json=payload, request=httpx.Request('POST', url)))
    result = transcription.RemoteWhisperTranscriptionProvider().transcribe(str(audio),
        # A different source name supplies no independent role-mapping proof.
        participant_metadata={'agent_name': 'Example, Alex', 'agent_correlation_status': 'RESOLVED'})
    turns = canonicalize_segments(result.segments_as_dicts())
    assert turns[2]['contextual_role']['role'] == 'homeowner'
    assert turns[2]['contextual_role']['grading_authorized'] is False
    assert turns[2]['speaker_role'] == 'unknown'
    assert not turns[2].get('speaker_role_reviewed')
    assert turns[2]['speaker_id'] == 'b'
    assert payload == before


def test_shared_enrichment_preserves_reviewed_roles_and_collisions():
    from speaker_role_evidence import enrich_speaker_evidence
    data = {'speaker_attribution': {'review_status': 'reviewed'}, 'timestamps': [
        dict(start=0, end=2, text='Yes', speaker_id='b', speaker_role='homeowner')]}
    assert enrich_speaker_evidence(data, {}) == data
    conflict = {'speaker_attribution': {'identity_collisions': [{'speaker_id': 'a'}]}, 'timestamps': [
        dict(start=0, end=4, speaker_id='a', speaker_role='unknown', text='My name is Jordan with Example Group on a recorded line.'),
        dict(start=5, end=7, speaker_id='a', speaker_role='unknown', text='How much debt do you have?'),
        dict(start=8, end=9, speaker_id='b', speaker_role='unknown', text='15000')]}
    out = enrich_speaker_evidence(conflict, {'agent_name': 'Jordan', 'agent_correlation_status': 'RESOLVED'})
    assert all(t['speaker_role'] == 'unknown' for t in out['timestamps'])
    assert all(not t['contextual_role']['grading_authorized'] for t in out['timestamps'])
