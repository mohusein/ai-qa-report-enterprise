"""Synthetic source evidence only; no providers, production data or writes."""
import copy
import json
from types import SimpleNamespace

import pytest

from calibration_profiles import PROFILES
from debt_branch_evidence import reviewed_branch_answers
from evidence_timestamps import locate_excerpt, validate_criterion_evidence
from program_calibration import validate_debt_branch_answers
from speaker_roles import recover_source_named_roles


def exchange(question='Are you currently enrolled in a debt relief program?', answer='No.'):
    common = dict(ingestion_id=7, recording_id='synthetic-recording', speaker_role_reviewed=True)
    return [dict(common, start=0, end=4, text=question, speaker='Agent', speaker_id='a', speaker_role='agent'),
            dict(common, start=5, end=6, text=answer, speaker='Customer', speaker_id='c', speaker_role='homeowner')]


@pytest.mark.parametrize('question,reply,field,value', [
    ('Are you currently enrolled in a debt relief program?', 'No.', 'current_enrollment', 'no'),
    ('Are you already enrolled in a debt settlement program?', 'Yes I am.', 'current_enrollment', 'yes'),
    ('Would you be interested in comparing your program options?', 'Yes.', 'comparison_interest', 'yes'),
    ('Would you like to compare your options?', 'No.', 'comparison_interest', 'no'),
    ('Are you current or behind on your payments?', "I’m current.", 'payment_status', 'current'),
    ('Are you up to date or are you behind with your payments?', 'Behind.', 'payment_status', 'behind'),
])
def test_missing_branch_recovers_exact_reviewed_answer_with_provenance(question, reply, field, value):
    segments = exchange(question, reply)
    before = copy.deepcopy(segments)
    recovered = validate_debt_branch_answers({}, segments, 20)[field]
    assert recovered['value'] == value
    assert recovered['recovery_method'] == 'reviewed_explicit_branch_exchange'
    assert recovered['evidence'][0]['question_context']['speaker_id'] == 'a'
    assert recovered['evidence'][0]['recording_id'] == 'synthetic-recording'
    assert segments == before


@pytest.mark.parametrize('change', ['unreviewed', 'truthy_flag', 'unknown_role', 'same_voice',
                                  'other_source', 'qualified_answer', 'hypothetical_question', 'overlap'])
def test_branch_recovery_cannot_invent_authority_or_meaning(change):
    turns = exchange()
    if change == 'unreviewed': turns[0].pop('speaker_role_reviewed')
    elif change == 'truthy_flag': turns[1]['speaker_role_reviewed'] = 'true'
    elif change == 'unknown_role': turns[1]['speaker_role'] = 'unknown'
    elif change == 'same_voice': turns[1]['speaker_id'] = 'a'
    elif change == 'other_source': turns[1]['recording_id'] = 'other'
    elif change == 'qualified_answer': turns[1]['text'] = 'No, actually I might be.'
    elif change == 'hypothetical_question': turns[0]['text'] = 'If someone asks are you currently enrolled in a debt relief program?'
    else: turns[1]['start'] = 3
    assert validate_debt_branch_answers({}, turns, 20)['current_enrollment']['value'] == 'unknown'


def test_conflicting_reviewed_exchanges_remain_unknown_even_with_model_answer():
    turns = exchange()
    turns += [dict(t, start=t['start'] + 10, end=t['end'] + 10) for t in exchange(answer='Yes.')]
    assert reviewed_branch_answers(turns, 30)['current_enrollment']['value'] == 'unknown'
    raw = {'current_enrollment': {'value': 'no', 'evidence': [dict(excerpt='No.',
        turn_index=1, question_turn_index=0, question_excerpt=turns[0]['text'])]}}
    assert validate_debt_branch_answers(raw, turns, 30)['current_enrollment']['value'] == 'unknown'


def test_bad_explicit_model_anchor_does_not_gain_a_fallback():
    raw = {'current_enrollment': {'value': 'no', 'evidence': [{'excerpt': 'Invented evidence'}]}}
    assert validate_debt_branch_answers(raw, exchange(), 20)['current_enrollment']['value'] == 'unknown'


def test_staff_question_alone_cannot_establish_customer_branch():
    turns = exchange()
    raw = {'current_enrollment': {'value': 'yes', 'evidence': [{'excerpt': turns[0]['text']}]}}
    assert validate_debt_branch_answers(raw, turns, 20)['current_enrollment']['value'] == 'unknown'


def test_enrolled_branch_excludes_months_behind_without_a_payment_answer():
    from program_calibration import debt_branch_exclusions
    answers = {'current_enrollment': {'value': 'yes'}, 'comparison_interest': {'value': 'yes'},
               'payment_status': {'value': 'unknown'}}
    excluded = debt_branch_exclusions(answers)
    assert excluded['DEBT_MONTHS_BEHIND'] is True
    assert excluded['DEBT_PAYMENT_STATUS'] is True
    answers['current_enrollment']['value'] = 'unknown'
    assert debt_branch_exclusions(answers)['DEBT_MONTHS_BEHIND'] is False


def test_indexed_quote_spans_adjacent_source_segments_and_revalidates():
    turns = [dict(t, speaker_id='a', speaker_role='agent', speaker='Agent') for t in exchange()]
    turns[0]['text'] = 'This call is being'
    turns[1]['text'] = 'recorded for quality purposes.'
    item = dict(status='pass', evidence=[{'segment_index': 0, 'excerpt': 'This call is being recorded for quality purposes.'}])
    result, error = validate_criterion_evidence(item, turns, 20)
    assert error is None
    assert result['evidence'][0]['start_seconds'] == 0
    assert result['evidence'][0]['end_seconds'] == 6
    assert result['evidence'][0]['speaker_role_reviewed'] is True
    assert validate_criterion_evidence(result, turns, 20)[1] is None
    turns[1]['recording_id'] = 'other'
    assert validate_criterion_evidence(item, turns, 20)[1] == 'excerpt_mismatch'


@pytest.mark.parametrize('change', ['different_voice', 'invalid_middle', 'later_quote', 'fragment_reply'])
def test_segment_anchor_cannot_skip_invalid_or_conflicting_source(change):
    turns = exchange()
    turns[0]['text'] = 'This call is being'
    turns[1]['text'] = 'recorded for quality purposes.'
    quote = 'This call is being recorded for quality purposes.'
    if change == 'different_voice': pass
    elif change == 'invalid_middle':
        turns[1].update(speaker_id='a', speaker_role='agent', speaker='Agent')
        turns.insert(1, dict(turns[0], start=4, end=4, text='Invalid turn'))
    elif change == 'later_quote':
        turns[1]['text'] = quote
    else:
        quote = 'No.'
        turns[1]['text'] = 'No, actually I might be.'
    item = dict(status='pass', evidence=[{'segment_index': 0, 'excerpt': quote}])
    assert validate_criterion_evidence(item, turns, 20)[1] == 'excerpt_mismatch'


def test_smart_apostrophe_is_punctuation_only_and_negation_is_preserved():
    turns = exchange(answer='I’m not enrolled in any debt relief program.')
    assert locate_excerpt("I'm not enrolled in any debt relief program", turns, 20)
    assert not locate_excerpt("I'm enrolled in any debt relief program", turns, 20)


def test_saved_source_bounds_disambiguate_repeated_quote_without_trusting_roles():
    turns = exchange()
    for t in turns:
        t.update(text='This call is being recorded.', speaker_role='unknown')
        t.pop('speaker_role_reviewed')
    assert not locate_excerpt(turns[0]['text'], turns, 20)
    saved = dict(excerpt=turns[1]['text'], start_seconds=5, end_seconds=6,
                 ingestion_id=7, recording_id='synthetic-recording',
                 speaker_role='agent', speaker_role_reviewed=True)
    result, error = validate_criterion_evidence(dict(status='pass', evidence=[saved]), turns, 20)
    assert error is None
    quote = result['evidence'][0]
    assert quote['start_seconds'] == 5 and quote['end_seconds'] == 6
    assert quote['speaker_role'] == 'unknown' and quote['speaker_role_reviewed'] is False


@pytest.mark.parametrize('change', [{'start_seconds': 4}, {'end_seconds': 7},
                                   {'recording_id': 'wrong'}, {'start_seconds': True}])
def test_invalid_saved_anchor_cannot_fall_back_to_a_quote_elsewhere(change):
    turns = exchange()
    turns[0]['text'] = 'This call is being recorded.'
    entry = dict(excerpt=turns[0]['text'], start_seconds=0, end_seconds=4,
                 ingestion_id=7, recording_id='synthetic-recording', **{})
    entry.update(change)
    assert validate_criterion_evidence(dict(status='pass', evidence=[entry]), turns, 20)[1] == 'excerpt_mismatch'


def test_display_label_change_does_not_erase_same_acoustic_identity():
    turns = exchange()
    turns[0]['text'] = 'This call is being'
    turns[1].update(text='recorded for quality purposes.', speaker_role='agent', speaker_id='a', speaker='SPEAKER_00')
    result = locate_excerpt('This call is being recorded for quality purposes', turns, 20)
    assert result and result[0]['speaker_id'] == 'a'
    turns[1]['speaker_id'] = 'other'
    assert not locate_excerpt('This call is being recorded for quality purposes', turns, 20)


def test_unrelated_unreviewed_turn_no_longer_blocks_reviewed_email_exchange():
    from test_debt_decision_validation import fixture, model_item
    from debt_decision_validation import validate_debt_decision
    metadata, previous, answers = fixture()
    item = model_item(metadata, 'DEBT_EMAIL', 'review_required')
    metadata['timestamp_segments'].append(dict(start=80, end=82, text='Unrelated background speech.',
        speaker_role='unknown', speaker_id='background', speaker_role_reviewed=False,
        ingestion_id=7, recording_id='r'))
    assert validate_debt_decision(item, previous, answers, metadata, 100)['status'] == 'pass'
    # Revoking review of an actual supporting turn still blocks the decision,
    # even though the previously located quote contains cached review flags.
    metadata['timestamp_segments'][0]['speaker_role_reviewed'] = False
    assert validate_debt_decision(item, previous, answers, metadata, 100)['status'] == 'review_required'


def test_partial_source_mapping_fills_unknown_without_promoting_human_review():
    turns = exchange()
    turns[0]['text'] = 'Hello, my name is Alex.'
    turns[1]['speaker_role'] = 'unknown'
    turns[1].pop('speaker_role_reviewed')
    data = dict(timestamps=turns, speaker_attribution={'status': 'partial'})
    before = copy.deepcopy(data)
    result = recover_source_named_roles(data, {'agent_correlation_status': 'RESOLVED', 'agent_name': 'Alex Example'})
    assert result['timestamps'][0] == turns[0]
    assert result['timestamps'][1]['speaker_role'] == 'homeowner'
    assert result['timestamps'][1].get('speaker_role_reviewed') is not True
    assert result['speaker_attribution']['method'] == 'vicidial_named_self_introduction'
    assert data == before


@pytest.mark.parametrize('change', ['conflicting_staff', 'reviewed_unknown', 'collision', 'unresolved_source'])
def test_partial_mapping_does_not_overwrite_review_or_conflicts(change):
    turns = exchange()
    turns[0]['text'] = 'Hello, my name is Alex.'
    turns[1]['speaker_role'] = 'unknown'
    turns[1].pop('speaker_role_reviewed')
    data = dict(timestamps=turns, speaker_attribution={'status': 'partial'})
    metadata = {'agent_correlation_status': 'RESOLVED', 'agent_name': 'Alex Example'}
    if change == 'conflicting_staff': turns[1]['speaker_role'] = 'banker'
    elif change == 'reviewed_unknown': turns[1]['speaker_role_reviewed'] = True
    elif change == 'collision': data['speaker_attribution']['identity_collisions'] = [{'speaker_id': 'c'}]
    else: metadata['agent_correlation_status'] = 'PENDING'
    assert recover_source_named_roles(data, metadata) is data


@pytest.mark.parametrize('flag', [True, False, 'true', 1, None])
def test_remote_ingestion_preserves_only_literal_source_review_flag(tmp_path, monkeypatch, flag):
    import httpx
    import transcription
    from transcript_segments import canonicalize_segments
    audio = tmp_path / 'synthetic.mp3'
    audio.write_bytes(b'synthetic audio')
    monkeypatch.setattr(transcription.config, 'WHISPER_API_URL', 'http://synthetic-worker')
    monkeypatch.setattr(transcription.config, 'WHISPER_API_KEY', 'synthetic-key')
    turns = exchange()
    for t in turns: t['speaker_role_reviewed'] = flag
    payload = dict(recording_id='synthetic', processing_status='completed', timestamps=turns,
                   speaker_attribution={'review_status': 'reviewed'}, duration_seconds=10)
    monkeypatch.setattr(httpx, 'post', lambda url, **kw: httpx.Response(200, json=payload,
        request=httpx.Request('POST', url)))
    result = transcription.RemoteWhisperTranscriptionProvider().transcribe(str(audio))
    stored = canonicalize_segments(result.segments_as_dicts())
    assert all(t['speaker_role_reviewed'] is (flag is True) for t in stored)


def test_historical_source_roles_refresh_after_metadata_correlation_without_retranscription():
    from speaker_role_evidence import refresh_stored_source_roles
    from transcript_segments import canonicalize_segments
    turns = exchange()
    for t in turns:
        t.update(speaker_role='unknown', speaker_role_reviewed=False)
    turns[0]['text'] = 'Hello, my name is Alex.'
    stored = canonicalize_segments(turns)
    before = copy.deepcopy(stored)
    metadata = {'agent_name': 'Alex Example', 'agent_correlation_status': 'RESOLVED'}
    refreshed, proof = refresh_stored_source_roles(stored, metadata)
    assert [t['speaker_role'] for t in refreshed] == ['agent', 'homeowner']
    assert [t['speaker_label'] for t in refreshed] == ['Agent', 'Customer']
    assert all(t['speaker_role_reviewed'] is False for t in refreshed)
    assert proof['human_review_created'] is False
    assert stored == before


def test_grouped_regrade_input_refreshes_each_recording_without_saving_source_edits(tmp_path, monkeypatch):
    import db
    from test_call_grouping import _database, _recording, assign_recording_to_group
    from ingestion.call_grouping import combined_group_transcript
    monkeypatch.setattr(db.config, 'DATABASE_URL', '')
    conn = _database(tmp_path, monkeypatch)
    try:
        row, metadata = _recording(conn, 1, duration=20, linkedid='synthetic-group')
        group = assign_recording_to_group(conn, row, metadata)[0]
        source = exchange()
        source[0]['text'] = 'Hello, my name is Alex.'
        for t in source:
            t.update(speaker_role='unknown', speaker_role_reviewed=False)
        metadata.update(agent_name='Alex Example', agent_correlation_status='RESOLVED')
        conn.execute('UPDATE IngestedRecordings SET transcription_segments_json=?, transcription_text=?, transcription_status=?, metadata_json=? WHERE ingestion_id=?',
            (json.dumps(source), 'Hello, my name is Alex. No.', 'completed', json.dumps(metadata), row['ingestion_id']))
        conn.commit()
        conn.execute('PRAGMA query_only=ON')
        transcript, rows, combined = combined_group_transcript(conn, group)
        assert [t['speaker_role'] for t in combined['timestamp_segments']] == ['agent', 'homeowner']
        assert combined['speaker_role_refreshes'][0]['recording_id'] == row['record_id']
        assert 'Agent:' in transcript and 'Customer:' in transcript
        assert all(t['speaker_role_reviewed'] is False for t in combined['timestamp_segments'])
        saved = conn.execute('SELECT transcription_segments_json FROM IngestedRecordings WHERE ingestion_id=?', (row['ingestion_id'],)).fetchone()[0]
        assert all(t['speaker_role'] == 'unknown' for t in json.loads(saved))
    finally:
        conn.close()


@pytest.mark.parametrize('classification,expected', [('pass', 'PASS'), ('fail', 'FAIL')])
def test_missing_branch_recovery_reaches_final_grade_without_extra_model_call(monkeypatch, classification, expected):
    import program_calibration as calibration
    turns = exchange()
    turns += [dict(t, start=t['start'] + 10, end=t['end'] + 10) for t in
              exchange('Are you current or behind on your payments?', 'Current.')]
    turns.append(dict(turns[0], start=20, end=24, text='A complete connected customer conversation.'))
    excluded = {'DEBT_ENROLLED_PROVIDER', 'DEBT_COMPARE_INTEREST',
                'DEBT_ENROLLED_UNSETTLED_AMOUNT', 'DEBT_MONTHS_BEHIND'}
    payload = {'summary': 'Synthetic', 'branch_answers': {}, 'criteria': [dict(
        criterion_id=c.criterion_id, status='review_required' if c.criterion_id in excluded else classification,
        evidence=[] if c.criterion_id in excluded else 'A complete connected customer conversation',
        rationale='Synthetic source classification') for c in PROFILES['DEBT'].criteria]}
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])
    monkeypatch.setattr(calibration, 'get_openai_client', lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setattr(calibration, 'detect_call_end', lambda *args: {})
    metadata = dict(timestamp_segments=turns, transcript_complete=True, transcript_status='completed', audio_duration_seconds=30)
    result = calibration.grade_program_call('A complete connected customer conversation', metadata, forced_program='DEBT')
    assert result['overall_status'] == expected
    assert result['score'] == (100 if classification == 'pass' else 0)
    for c in result['criteria']:
        if c['criterion_id'] in excluded:
            assert c['status'] == 'not_applicable'
            assert c['applicability_proof']['current_enrollment']['value'] == 'no'
    assert len(calls) == 1
