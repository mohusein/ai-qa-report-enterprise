import copy
import pytest
from context_speaker_roles import infer_context_roles
from transcript_segments import canonicalize_segments
from speaker_role_validation import evaluate, review_template


def fixture():
    metadata = {'agent_name': 'Example, Jordan', 'agent_correlation_status': 'RESOLVED', 'transfer_status': 'XFER'}
    rows = [
        {'start': 0, 'end': 4, 'speaker_id': 'A', 'speaker_role': 'agent', 'text': 'My name is Jordan with Example Group on a recorded line.'},
        {'start': 5, 'end': 7, 'speaker_id': 'A', 'speaker_role': 'agent', 'text': 'How much credit card debt do you have?'},
        {'start': 8, 'end': 9, 'speaker_id': 'B', 'speaker_role': 'unknown', 'text': 'About 30 thousand.'},
        {'start': 10, 'end': 12, 'speaker_id': 'A', 'speaker_role': 'agent', 'text': 'Let me bring a specialist on the line.'},
        {'start': 13, 'end': 15, 'speaker_id': 'C', 'speaker_role': 'unknown', 'text': 'Hi, this is Morgan with Example Financial. How can I help you?'},
    ]
    return {'timestamps': rows, 'speaker_attribution': {'status': 'partial'}}, metadata


def test_context_combines_signals_but_preserves_grading_contract_and_input():
    data, metadata = fixture()
    before = copy.deepcopy(data)
    out = infer_context_roles(data, metadata)
    assert data == before
    assert out['timestamps'][1]['contextual_role']['role'] == 'agent'
    assert out['timestamps'][2]['contextual_role']['role'] == 'homeowner'
    assert out['timestamps'][4]['contextual_role']['role'] == 'banker'
    canonical = canonicalize_segments(out['timestamps'])
    assert all(t['contextual_role']['grading_authorized'] is False for t in canonical)
    assert [{k: v for k, v in t.items() if k != 'contextual_role'} for t in canonical] == [
        {k: v for k, v in t.items() if k != 'contextual_role'}
        for t in canonicalize_segments(before['timestamps'])]
    assert out['speaker_attribution']['status'] == 'partial'
    assert not out['speaker_attribution']['context_role_analysis']['grading_authorized']


@pytest.mark.parametrize('change', ['no_anchor', 'same_voice', 'late', 'reported', 'no_topic', 'invalid_time', 'missing_voice'])
def test_questions_and_answers_alone_never_authorize_customer_role(change):
    data, metadata = fixture()
    if change == 'no_anchor':
        metadata['agent_correlation_status'] = 'PENDING'
        for t in data['timestamps']: t['speaker_role'] = 'unknown'
    elif change == 'same_voice': data['timestamps'][2]['speaker_id'] = 'A'
    elif change == 'late': data['timestamps'][2].update(start=40, end=41)
    elif change == 'reported': data['timestamps'][1]['text'] = 'He said how much credit card debt do you have?'
    elif change == 'no_topic': data['timestamps'][1]['text'] = 'How are you?'
    elif change == 'invalid_time': data['timestamps'][2]['end'] = 8
    elif change == 'missing_voice': data['timestamps'][2]['speaker_id'] = 'UNKNOWN'
    out = infer_context_roles(data, metadata)
    assert out['timestamps'][2]['contextual_role']['role'] == 'unknown'
    assert out['timestamps'][2]['speaker_role'] == 'unknown'


def test_collisions_and_supplied_staff_roles_are_not_overridden():
    data, metadata = fixture()
    data['timestamps'][2]['speaker_role'] = 'banker'
    out = infer_context_roles(data, metadata)
    assert out['timestamps'][2]['contextual_role']['status'] == 'conflict'
    assert out['timestamps'][2]['speaker_role'] == 'banker'
    data, metadata = fixture()
    data['speaker_attribution']['identity_collisions'] = [{'speaker_id': 'B'}]
    out = infer_context_roles(data, metadata)
    assert out['timestamps'][2]['contextual_role']['role'] == 'unknown'


def test_reused_customer_voice_after_handoff_stays_in_conflict():
    data, metadata = fixture()
    data['timestamps'][2]['speaker_role'] = 'homeowner'
    data['timestamps'][4]['speaker_id'] = 'B'
    out = infer_context_roles(data, metadata)
    assert out['timestamps'][4]['contextual_role']['status'] == 'conflict'
    assert out['timestamps'][4]['contextual_role']['role'] == 'unknown'
    assert out['timestamps'][4]['speaker_role'] == 'unknown'


def test_contextual_customer_then_staff_greeting_is_not_a_clean_new_identity():
    data, metadata = fixture()
    data['timestamps'][4]['speaker_id'] = 'B'
    out = infer_context_roles(data, metadata)
    assert out['timestamps'][2]['contextual_role']['role'] == 'homeowner'
    assert out['timestamps'][4]['contextual_role']['status'] == 'conflict'
    assert out['timestamps'][4]['speaker_role'] == 'unknown'


def test_handoff_context_and_source_confirmation_required_for_incoming_role():
    for change in ('source', 'handoff', 'reported'):
        data, metadata = fixture()
        if change == 'source': metadata['transfer_status'] = ''
        elif change == 'handoff': data['timestamps'][3]['text'] = 'Any questions?'
        else: data['timestamps'][4]['text'] = 'She said this is Morgan. How can I help you?'
        assert infer_context_roles(data, metadata)['timestamps'][4]['contextual_role']['role'] == 'unknown'


def test_reviewed_identity_is_authoritative():
    data, metadata = fixture()
    data['speaker_attribution']['review_status'] = 'reviewed'
    assert infer_context_roles(data, metadata) is data


def test_legacy_recording_review_is_also_authoritative():
    data, metadata = fixture()
    data['speaker_attribution'].update(method='reviewed_recording', reviewed_by='human')
    assert infer_context_roles(data, metadata) is data


def test_customers_questions_do_not_create_staff_anchors():
    data, metadata = fixture()
    data['timestamps'][2]['text'] = 'How much debt do you handle? What are your fees?'
    assert infer_context_roles(data, metadata)['timestamps'][2]['contextual_role']['role'] == 'unknown'


def test_context_does_not_make_unreviewed_roles_pass_the_release_gate():
    data, metadata = fixture()
    data['speaker_attribution']['audio_sha256'] = 'fixture-audio'
    out = infer_context_roles(data, metadata)
    reference = review_template(data, 'fixture-audio')
    reference.update(review_status='reviewed', reviewed_by='synthetic fixture', reviewed_at='2026-10-22T00:00:00Z')
    for row, role, person in zip(reference['utterances'],
            ['agent', 'agent', 'homeowner', 'agent', 'banker'], ['staff', 'staff', 'customer', 'staff', 'specialist']):
        row.update(expected_role=role, participant_id=person)
    result = evaluate(out, reference, 'fixture-audio')
    assert not result['validated']
    assert result['unresolved_indexes'] == [2, 4]
