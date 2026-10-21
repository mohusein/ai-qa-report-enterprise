import json

import httpx

import transcription


def test_remote_whisper_maps_timestamps_and_confidence(tmp_path, monkeypatch):
    audio = tmp_path / "recording-123.mp3"
    audio.write_bytes(b"audio")
    monkeypatch.setattr(transcription.config, "WHISPER_API_URL", "http://worker:8001")
    monkeypatch.setattr(transcription.config, "WHISPER_API_KEY", "secret")
    monkeypatch.setattr(transcription.config, "WHISPER_TIMEOUT", 30)
    payload = {
        "recording_id": "recording-123", "processing_status": "completed",
        "model": "small.en", "language": "en", "duration_seconds": 2.2,
        "confidence": 0.91, "transcript": "hello",
        "timestamps": [{
            "start": 0.0, "end": 2.2, "text": "hello", "confidence": 0.91,
            "avg_logprob": -0.09, "no_speech_probability": 0.01,
        }],
    }
    request = httpx.Request("POST", "http://worker:8001/v1/transcriptions")
    monkeypatch.setattr(
        httpx, "post", lambda *args, **kwargs: httpx.Response(200, json=payload, request=request)
    )
    result = transcription.RemoteWhisperTranscriptionProvider().transcribe(str(audio))
    assert result.provider == "whisper_api"
    assert result.model == "small.en"
    assert result.confidence == 0.91
    assert result.segments[0].avg_logprob == -0.09


def test_remote_whisper_network_failure_is_retryable(tmp_path, monkeypatch):
    audio = tmp_path / "recording-123.mp3"
    audio.write_bytes(b"audio")
    monkeypatch.setattr(transcription.config, "WHISPER_API_URL", "http://worker:8001")
    monkeypatch.setattr(transcription.config, "WHISPER_API_KEY", "secret")
    monkeypatch.setattr(transcription.config, "WHISPER_TIMEOUT", 30)
    request = httpx.Request("POST", "http://worker:8001/v1/transcriptions")
    monkeypatch.setattr(
        httpx, "post", lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ConnectError("offline", request=request))
    )
    try:
        transcription.RemoteWhisperTranscriptionProvider().transcribe(str(audio))
    except transcription.WhisperServiceUnavailable:
        pass
    else:
        raise AssertionError("Expected retryable availability error")


def test_requeue_does_not_consume_processing_attempt(tmp_path, monkeypatch):
    import db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "queue.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source, remote_path, filename, remote_size, remote_modified_at,
            status, processing_attempts, discovered_at, updated_at)
           VALUES ('test','remote','call.mp3',5,1,'transcribing',1,?,?)""",
        (now, now),
    )
    conn.commit()
    ingestion_id = conn.execute("SELECT ingestion_id FROM IngestedRecordings").fetchone()[0]
    conn.execute("UPDATE IngestedRecordings SET processing_token='test-token' WHERE ingestion_id=?", (ingestion_id,))
    conn.commit()
    db.requeue_ingestion(conn, ingestion_id, "offline", 60, processing_token="test-token")
    row = conn.execute(
        "SELECT status, processing_attempts, next_attempt_at, local_path FROM IngestedRecordings"
    ).fetchone()
    conn.close()
    assert row[0] == "queued"
    assert row[1] == 0
    assert row[2]

def test_normal_transcription_sends_only_bounded_participant_context(tmp_path, monkeypatch):
    audio=tmp_path/'call.mp3';audio.write_bytes(b'audio')
    monkeypatch.setattr(transcription.config,'WHISPER_API_URL','http://worker:8001')
    monkeypatch.setattr(transcription.config,'WHISPER_API_KEY','secret')
    monkeypatch.setattr(transcription.config,'TRANSCRIPTION_PROVIDER','whisper_api')
    monkeypatch.setattr(transcription.config,'ENABLE_TRANSCRIPTION_FALLBACK',False)
    captured={}
    def post(url,**kwargs):
        captured.update(kwargs)
        return httpx.Response(200,json={'recording_id':'call','processing_status':'completed','transcript':'Hello','timestamps':[{'start':0,'end':1,'text':'Hello','speaker_id':'SPEAKER_00','speaker_role':'agent'}]},request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx,'post',post)
    metadata={'agent_name':'Jane Smith','agent_username':'jsmith','lead_first_name':'Daniel','transfer_status':'XFER','api_key':'do-not-send','speaker_role':'agent','transcript':'private unrelated text','customer_name':['invalid']}
    result=transcription.transcribe_audio(str(audio),metadata)
    assert json.loads(captured['data']['participant_metadata'])=={'agent_name':'Jane Smith','agent_username':'jsmith','lead_first_name':'Daniel','transfer_status':'XFER'}
    assert result.segments[0].speaker_role=='agent'
    assert metadata['api_key']=='do-not-send'

def test_participant_context_is_bounded_and_rejects_role_claims():
    context=transcription._participant_context({'agent_name':'A'*1000,'lead_first_name':'Dan\x00iel','speaker_role':'agent','roles':{'SPEAKER_00':'agent'},'WHISPER_API_KEY':'secret','customer_name':42})
    assert context=={'agent_name':'A'*200,'lead_first_name':'Dan iel'}
    assert transcription._participant_context(None)=={}


def test_remote_fallback_receives_context_without_changing_other_provider_contract(tmp_path,monkeypatch):
    audio=tmp_path/'fallback.mp3';audio.write_bytes(b'audio')
    monkeypatch.setattr(transcription.config,'WHISPER_API_URL','http://worker:8001')
    monkeypatch.setattr(transcription.config,'WHISPER_API_KEY','secret')
    monkeypatch.setattr(transcription.config,'TRANSCRIPTION_PROVIDER','openai')
    monkeypatch.setattr(transcription.config,'TRANSCRIPTION_FALLBACK_PROVIDER','whisper_api')
    monkeypatch.setattr(transcription.config,'ENABLE_TRANSCRIPTION_FALLBACK',True)
    class Broken:
        name='openai'
        def transcribe(self,path,prompt=None):raise RuntimeError('synthetic unavailable')
    remote=transcription.RemoteWhisperTranscriptionProvider()
    monkeypatch.setattr(transcription,'_provider',lambda name:remote if name=='whisper_api' else Broken())
    def post(url,**kwargs):
        assert json.loads(kwargs['data']['participant_metadata'])=={'agent_name':'Jane'}
        return httpx.Response(200,json={'recording_id':'fallback','processing_status':'completed','transcript':'Hello','timestamps':[{'start':0,'end':1,'text':'Hello','speaker':'UNKNOWN'}]},request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx,'post',post)
    result=transcription.transcribe_audio(str(audio),{'agent_name':'Jane'})
    assert result.fallback_used is True
    assert result.segments[0].speaker_role is None
