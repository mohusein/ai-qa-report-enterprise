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
