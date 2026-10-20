import json

from speaker_preview import SpeakerPreviews


def test_job_status_survives_new_api_instance(tmp_path, monkeypatch):
    monkeypatch.setenv('SPEAKER_PREVIEW_DIR', str(tmp_path))
    first = SpeakerPreviews()
    first.write_status(4454, {'status': 'processing'})
    assert SpeakerPreviews().status(4454) == {'status': 'processing'}


def test_completed_transcript_is_loaded_without_overwriting_saved_source(tmp_path, monkeypatch):
    monkeypatch.setenv('SPEAKER_PREVIEW_DIR', str(tmp_path))
    previews = SpeakerPreviews()
    previews.path(4454).write_text(json.dumps({'text': 'Agent: Hello', 'metadata': {'speaker_preview': True}}))
    assert previews.load(4454, lambda _: ('saved source', {})) == ('Agent: Hello', {'speaker_preview': True})
    assert previews.status(4454) == {'status': 'completed'}
