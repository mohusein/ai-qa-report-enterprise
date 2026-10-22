import json
from types import SimpleNamespace

import pytest

from grading_budget import Budget, bounded_grading, budget_client, can_request
from grading_contract import response_format
from calibration_profiles import PROFILES
from tests.test_review_recovery import seeded


def test_schema_rejects_mixed_anchor_modes():
    from jsonschema import validate, ValidationError
    schema = response_format(PROFILES['DEBT'])['json_schema']['schema']['properties']['criteria']['items']['properties']['evidence']['items']
    ordinary = dict(excerpt='This call is recorded', segment_index=0,
                    turn_index=None, question_turn_index=None, question_excerpt=None)
    validate(ordinary, schema)
    with pytest.raises(ValidationError):
        validate({**ordinary, 'turn_index': 0}, schema)
    validate({**ordinary, 'segment_index': None, 'turn_index': 1,
              'question_turn_index': 0, 'question_excerpt': 'Is that correct?'}, schema)


def test_optional_repair_preflight_matches_transport_accounting(monkeypatch):
    calls = []
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kwargs: calls.append(kwargs) or SimpleNamespace(usage=None))))
    client.with_options = lambda **kwargs: client
    options = dict(messages=[dict(role='user', content='x'*100)])
    budget = Budget(max_requests=2, max_units=4300)
    with bounded_grading(budget):
        assert can_request(options)
        budget_client(client).chat.completions.create(**options)
        assert not can_request(options)
    assert len(calls) == 1


def test_failed_attempt_usage_is_saved_without_replacing_grade(seeded, monkeypatch):
    import timestamp_regrade as jobs
    from tests.test_review_recovery import manifest_for
    from review_recovery import create
    from grading_budget import BudgetExceeded, _current
    job = create(seeded, manifest_for(seeded, limit=1))
    before = seeded.execute('SELECT grading_json FROM CallEvaluations WHERE evaluation_id=1').fetchone()[0]
    def fail(*args):
        budget = _current.get()
        budget.requests = 1
        budget.input_tokens = 20
        raise BudgetExceeded('private provider data')
    monkeypatch.setattr(jobs, 'evaluate_routed_call', fail)
    jobs.set_job_status(job, 'resume')
    jobs.process_regrade_batch(job_id=job)
    item = seeded.execute('SELECT * FROM RegradeItems WHERE job_id=?', (job,)).fetchone()
    assert item['status'] == 'failed' and item['error'] == 'BudgetExceeded'
    usage = json.loads(item['budget_usage_json'])
    assert len(usage) == 1 and usage[0]['requests'] == 1 and usage[0]['input_tokens'] == 20
    assert seeded.execute('SELECT grading_json FROM CallEvaluations WHERE evaluation_id=1').fetchone()[0] == before


def test_optional_repair_budget_preserves_first_response(monkeypatch):
    import program_calibration as calibration
    from tests.test_grading_recovery_contract import payload, meta
    first = payload('VA')
    first['criteria'][0].update(status='review_required', evidence=[], rationale='unresolved')
    calls = []
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kwargs: calls.append(kwargs) or SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(first)))], usage=None))))
    client.with_options = lambda **kwargs: client
    monkeypatch.setattr(calibration, 'get_openai_client', lambda: budget_client(client))
    monkeypatch.setattr(calibration, 'detect_call_end', lambda *args: {})
    with bounded_grading(Budget(max_requests=1)) as budget:
        result = calibration.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(calls) == 1 and budget.usage_missing_requests == 1
    assert result['overall_status'] == 'REVIEW_REQUIRED' and result['score'] is None
    assert result['criteria'][1]['status'] == 'pass'


def test_missing_duration_recovers_from_audio_without_mutating_metadata(tmp_path, monkeypatch):
    from tests.test_call_grouping import _database, _recording, assign_recording_to_group
    from ingestion.call_grouping import combined_group_transcript
    import audio_validation
    conn = _database(tmp_path, monkeypatch)
    row, metadata = _recording(conn, 1, duration=60, linkedid='duration-recovery')
    group = assign_recording_to_group(conn, row, metadata)[0]
    metadata['audio_duration_seconds'] = None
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
