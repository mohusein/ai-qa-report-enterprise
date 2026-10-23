import json
import subprocess
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('stored_duration', [None, True, -1, 'nan', 'inf', 'invalid'])
def test_missing_duration_recovers_from_audio_without_mutating_metadata(tmp_path, monkeypatch, stored_duration):
    from tests.test_call_grouping import _database, _recording, assign_recording_to_group
    from ingestion.call_grouping import combined_group_transcript
    import audio_validation
    conn = _database(tmp_path, monkeypatch)
    row, metadata = _recording(conn, 1, duration=60, linkedid='duration-recovery')
    group = assign_recording_to_group(conn, row, metadata)[0]
    metadata['audio_duration_seconds'] = stored_duration
    stored = json.dumps(metadata)
    conn.execute('UPDATE IngestedRecordings SET metadata_json=? WHERE ingestion_id=?',
                 (stored, row['ingestion_id']))
    conn.commit()
    monkeypatch.setattr(audio_validation, 'probe_audio_format', lambda _: SimpleNamespace(duration_seconds=75))
    _, _, result = combined_group_transcript(conn, group)
    assert result['audio_duration_seconds'] == 75
    assert conn.execute('SELECT metadata_json FROM IngestedRecordings WHERE ingestion_id=?',
                        (row['ingestion_id'],)).fetchone()[0] == stored
    conn.execute('UPDATE IngestedRecordings SET transcription_segments_json=? WHERE ingestion_id=?',
                 (json.dumps([dict(start=70, end=75.516, text='The final spoken words')]), row['ingestion_id']))
    conn.commit()
    _, _, result = combined_group_transcript(conn, group)
    assert result['timestamp_segments'][0]['end'] == 75
    assert result['timestamp_segments'][0]['audio_boundary_clipped_seconds'] == pytest.approx(.516)
    conn.execute('UPDATE IngestedRecordings SET transcription_segments_json=? WHERE ingestion_id=?',
                 (json.dumps([dict(start=70, end=75.6, text='The final spoken words')]), row['ingestion_id']))
    conn.commit()
    with pytest.raises(ValueError, match='timestamps exceed'):
        combined_group_transcript(conn, group)
    monkeypatch.setattr(audio_validation, 'probe_audio_format', lambda _: (_ for _ in ()).throw(audio_validation.AudioValidationError('bad')))
    with pytest.raises(ValueError, match='Full audio duration is unavailable'):
        combined_group_transcript(conn, group)
    conn.close()


def test_audio_probe_timeout_is_a_validation_failure(tmp_path, monkeypatch):
    import audio_validation
    source = tmp_path / 'audio.mp3'
    source.write_bytes(b'audio')
    monkeypatch.setattr(audio_validation, '_ffmpeg_binary', lambda _: 'ffprobe')
    def timeout(command, **options):
        assert options['timeout'] == 30
        raise subprocess.TimeoutExpired(command, options['timeout'])
    monkeypatch.setattr(audio_validation.subprocess, 'run', timeout)
    with pytest.raises(audio_validation.AudioValidationError, match='FFprobe'):
        audio_validation.probe_audio_format(source)
