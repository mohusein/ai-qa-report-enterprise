"""Senior review reproductions using synthetic source turns."""
import pytest

from criterion_credit import finalize_question_credit
from evidence_timestamps import validate_criterion_evidence
from program_calibration import validate_debt_branch_answers


def turns(question='Are you enrolled in a debt relief program?', reply='No.'):
    common = dict(ingestion_id=71, recording_id='synthetic', speaker_role_reviewed=True)
    return [dict(common, text=question, start=0, end=3, speaker_role='agent', speaker_id='a'),
            dict(common, text=reply, start=4, end=6, speaker_role='homeowner', speaker_id='c')]


def item(evidence):
    return dict(status='pass', points=3, points_earned=1, evidence=evidence)


@pytest.mark.parametrize('quote', ['$15,000', '15 thousand'])
def test_indexed_currency_retains_legacy_supported_partial_credit(quote):
    source = turns(reply=quote)
    result, error = validate_criterion_evidence(item([dict(segment_index=1, excerpt=quote)]), source, 20)
    assert error is None
    assert finalize_question_credit(result)['status'] == 'pass'
    assert result['points_earned'] == 1


def test_indexed_reviewed_numeric_amount_retains_source_context():
    source = turns('How much credit card debt do you have?', '15,000')
    result, error = validate_criterion_evidence(item([dict(segment_index=1, excerpt='15,000')]), source, 20)
    assert error is None and result['status'] == 'pass'
    assert result['evidence'][0]['amount_context'][0]['speaker_role'] == 'agent'
    assert validate_criterion_evidence(result, source, 20)[0]['status'] == 'pass'


@pytest.mark.parametrize('kind', ['reply', 'amount'])
def test_denied_nested_context_cannot_authorize_credit(kind):
    source = turns('Do you have income?' if kind == 'reply' else 'How much credit card debt do you have?',
                   'Yes.' if kind == 'reply' else '15,000')
    source[0]['contextual_role'] = {'grading_authorized': False}
    entry = (dict(turn_index=1, question_turn_index=0, question_excerpt=source[0]['text'], excerpt='Yes.')
             if kind == 'reply' else dict(amount_turn_index=1, excerpt='15,000'))
    result, error = validate_criterion_evidence(item([entry]), source, 20)
    assert error is None and result['evidence_verified']
    assert result['role_authority_status'] == 'unresolved'
    assert finalize_question_credit(result)['status'] == 'review_required'
    assert result['points_earned'] is None


@pytest.mark.parametrize('field,value', [('recording_id', 'wrong'), ('ingestion_id', 99)])
@pytest.mark.parametrize('citation', [0, 1])
def test_reviewed_branch_fallback_keeps_explicit_source_constraints(field, value, citation):
    source = turns()
    entries = [dict(segment_index=i, excerpt=s['text']) for i, s in enumerate(source)]
    entries[citation][field] = value
    result = validate_debt_branch_answers({'current_enrollment':dict(value='no', evidence=entries)}, source, 20)
    assert result['current_enrollment']['value'] == 'unknown'


@pytest.mark.parametrize('with_question', [False, True])
def test_complete_payment_fact_is_supported_with_or_without_its_question(with_question):
    source = turns('Are you current on your payments?', 'I am current on my payments')
    entries = [dict(segment_index=i, excerpt=source[i]['text']) for i in ([0,1] if with_question else [1])]
    result = validate_debt_branch_answers({'payment_status':dict(value='current', evidence=entries)}, source, 20)
    assert result['payment_status']['value'] == 'current'


def test_payment_context_still_rejects_contradiction():
    source = turns('Are you current on your payments?', 'I am behind on my payments')
    entries = [dict(segment_index=i, excerpt=s['text']) for i, s in enumerate(source)]
    result = validate_debt_branch_answers({'payment_status':dict(value='current', evidence=entries)}, source, 20)
    assert result['payment_status']['value'] == 'unknown'


@pytest.mark.parametrize('entry', [
    dict(turn_index=-1, segment_index=None, excerpt='No.'),
    dict(turn_index=True, segment_index=None, excerpt='No.'),
    dict(turn_index=1, segment_index=1, excerpt='No.'),
])
def test_contextual_reply_repair_cannot_bypass_invalid_or_mixed_indexes(entry):
    source = turns()
    result, error = validate_criterion_evidence(item([dict(segment_index=0, excerpt=source[0]['text']), entry]), source, 20)
    assert error == 'excerpt_mismatch'
    assert result['status'] == 'review_required'


def test_nullable_segment_index_cannot_float_an_explicit_turn_to_another_reply():
    source = turns()
    source.append(dict(source[1], start=10, end=12))
    result, error = validate_criterion_evidence(item([dict(segment_index=0, excerpt=source[0]['text']),
        dict(turn_index=2, segment_index=None, excerpt='No.')]), source, 20)
    assert error is None
    assert result['evidence'][1]['start_seconds'] == 10
    assert result['status'] == 'review_required'


def test_semantic_repair_does_not_erase_an_original_points_conflict():
    from criterion_credit import retain_model_credit
    from debt_decision_validation import validate_debt_decision
    from test_debt_decision_validation import fixture
    metadata, previous, answers = fixture()
    raw = dict(criterion_id='DEBT_EMAIL', status='fail', points=3, points_earned=1,
               evidence=metadata['timestamp_segments'][5]['text'], rationale='Original model failure')
    retain_model_credit(raw, 3)
    validated, error = validate_criterion_evidence(raw, metadata['timestamp_segments'], 100)
    assert error is None
    result = validate_debt_decision(validated, previous, answers, metadata, 100)
    assert result['rule_validation']['code'] == 'email_request_after_branch'
    result['decision_support_status'] = 'rule_verified'
    finalize_question_credit(result)
    assert result['status'] == 'review_required' and result['points_earned'] is None
    assert result['model_credit']['status'] == 'fail'
    assert result['scoring_conflict']['rejected_status'] == 'fail'
    assert result['scoring_conflict']['rejected_points'] == 1
