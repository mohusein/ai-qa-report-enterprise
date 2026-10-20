import json
from pathlib import Path
from types import SimpleNamespace

import audio_validation as audio
from ingestion import worker
import program_calibration as calibration


def test_extensionless_mp3_is_detected_by_content_and_prepared_for_whisper(tmp_path, monkeypatch):
    source = tmp_path / "20260820-153851_66761_9566385391_DEBT_V8201538300000066761_cogrady"
    source.write_bytes(b"ID3valid-audio-placeholder")
    monkeypatch.setattr(audio, "probe_audio_format", lambda _: audio.AudioProbe("mp3", 187.0, 8000, 1, 16000))
    prepared, probe, cleanup = audio.prepare_audio_for_transcription(source)
    try:
        assert prepared.suffix == ".mp3"
        assert prepared.read_bytes() == source.read_bytes()
        assert source.exists()
        assert probe.sample_rate == 8000 and probe.channels == 1
    finally:
        cleanup.unlink(missing_ok=True)


def test_probe_accepts_8khz_mono_telephone_mp3(tmp_path, monkeypatch):
    source = tmp_path / "call"
    source.write_bytes(b"audio")
    payload = {"format": {"format_name": "mp3", "duration": "187.2", "bit_rate": "16000"},
               "streams": [{"codec_type": "audio", "sample_rate": "8000", "channels": 1}]}
    monkeypatch.setattr(audio, "_ffmpeg_binary", lambda _: "ffprobe")
    monkeypatch.setattr(audio.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(payload)))
    result = audio.probe_audio_format(source)
    assert (result.format_name, result.sample_rate, result.channels, result.bit_rate) == ("mp3", 8000, 1, 16000)


def test_empty_transcript_retries_once_with_normalized_audio(tmp_path, monkeypatch):
    source = tmp_path / "call"
    source.write_bytes(b"audio")
    prepared = tmp_path / "prepared.mp3"; prepared.write_bytes(b"audio")
    normalized = tmp_path / "normalized.wav"; normalized.write_bytes(b"wav")
    probe = audio.AudioProbe("mp3", 187.0, 8000, 1, 16000)
    monkeypatch.setattr(worker, "prepare_audio_for_transcription", lambda _: (prepared, probe, None))
    monkeypatch.setattr(worker, "normalize_audio_for_retry", lambda _: normalized)
    engine = SimpleNamespace(calls=[], transcribe_audio=lambda path, metadata=None: engine.calls.append(path) or ("" if len(engine.calls) == 1 else "agent customer substantive debt conversation"))
    transcript, metadata = worker.transcribe_validated_audio(engine, source)
    assert len(engine.calls) == 2
    assert transcript.startswith("agent customer")
    assert metadata["transcript_word_count"] == 5


def test_xfer_disposition_outranks_incidental_callback_wording():
    result = calibration.classify_call_type(
        "If we disconnect, call me back. We completed a substantive customer conversation.",
        {"transfer_status": "XFER"}, {"call_end_reason": "COMPLETED"},
    )
    assert result == "COMPLETE_CALL"


def test_recording_66761_is_not_non_gradable_from_filename_or_xfer_metadata():
    filename = "20260820-153851_66761_9566385391_DEBT_V8201538300000066761_cogrady"
    assert Path(filename).suffix == ""
    assert calibration.classify_call_type(
        "Please call me back if disconnected. Agent and customer discuss debt qualification and transfer.",
        {"filename": filename, "source_program": "DEBT", "call_status": "XFER"},
        {"call_end_reason": "COMPLETED"},
    ) == "COMPLETE_CALL"

def test_remote_422_empty_output_gets_one_normalized_retry(tmp_path,monkeypatch):
    from transcription import EmptyTranscriptionOutputError
    source=tmp_path/'source.mp3';source.write_bytes(b'test-only')
    normalized=tmp_path/'retry.wav';normalized.write_bytes(b'test-only')
    monkeypatch.setattr(worker,'prepare_audio_for_transcription',lambda _:(source,audio.AudioProbe('mp3',2,16000,1,16000),None))
    monkeypatch.setattr(worker,'normalize_audio_for_retry',lambda _:normalized)
    attempts=[]
    def transcribe(path,metadata):
        attempts.append(path)
        if len(attempts)==1:raise EmptyTranscriptionOutputError('empty')
        return 'Recovered speech'
    text,_=worker.transcribe_validated_audio(SimpleNamespace(transcribe_audio=transcribe),source)
    assert text=='Recovered speech'
    assert attempts==[str(source),str(normalized)]

def test_repeated_remote_empty_output_stops_after_one_retry(tmp_path,monkeypatch):
    import pytest
    from transcription import EmptyTranscriptionOutputError
    source=tmp_path/'source.mp3';source.write_bytes(b'test-only')
    normalized=tmp_path/'retry.wav';normalized.write_bytes(b'test-only')
    monkeypatch.setattr(worker,'prepare_audio_for_transcription',lambda _:(source,audio.AudioProbe('mp3',2,16000,1,16000),None))
    monkeypatch.setattr(worker,'normalize_audio_for_retry',lambda _:normalized)
    attempts=[]
    def empty(path,metadata):
        attempts.append(path);raise EmptyTranscriptionOutputError('empty')
    with pytest.raises(worker.EmptyTranscriptionError,match='no AI grade was saved'):
        worker.transcribe_validated_audio(SimpleNamespace(transcribe_audio=empty),source)
    assert len(attempts)==2
