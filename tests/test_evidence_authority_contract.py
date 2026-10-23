"""Synthetic reproductions of the 7440 failure shapes; no customer transcript."""
import copy

import pytest

from evidence_timestamps import validate_criterion_evidence
from criterion_credit import finalize_question_credit
from program_calibration import validate_debt_branch_answers


def source(texts, roles=None):
    return [dict(text=text, start=i * 4, end=i * 4 + 3,
                 speaker_id=f'voice-{i % 2}', speaker_role=(roles or ['unknown'] * len(texts))[i],
                 ingestion_id=71, recording_id='synthetic-recording') for i, text in enumerate(texts)]


@pytest.mark.parametrize('texts', [
    ['Hello there', 'My name is Avery from Example Company'],
    ['Do you have any unsecured personal loans?', 'No, okay'],
    ['Do you currently have an income?', 'Yes.'],
    ['You are eligible for the program', 'Yes.'],
])
def test_exact_indexed_unknown_turns_are_displayable_without_credit(texts):
    segments = source(texts)
    segments[1]['speaker_id'] = segments[0]['speaker_id']
    original = copy.deepcopy(segments)
    item, error = validate_criterion_evidence(dict(status='pass', points=5, points_earned=5,
        evidence=[dict(segment_index=i, excerpt=t) for i, t in enumerate(texts)]), segments, 30)
    assert error is None
    assert len(item['evidence']) == 2
    assert item['evidence_location_status'] == 'located'
    assert item['role_authority_status'] == 'unresolved'
    assert item['decision_support_status'] == 'unresolved'
    assert item['status'] == 'review_required'
    assert finalize_question_credit(item)['points_earned'] is None
    assert segments == original


def test_partial_failure_preserves_located_quotes_separately_from_rejected():
    segments = source(['This quote is present'])
    item, error = validate_criterion_evidence(dict(status='pass', evidence=[
        dict(segment_index=0, excerpt=segments[0]['text']),
        dict(segment_index=0, excerpt='An invented quote')]), segments, 30)
    assert error == 'excerpt_mismatch'
    assert len(item['evidence']) == 1
    assert item['evidence_verified'] is False
    assert item['evidence_location_status'] == 'partial'
    assert len(item['unverified_evidence']) == 1


def test_script_progression_and_empty_evidence_cannot_establish_enrollment():
    from debt_branch_evidence import source_reply_supports_branch
    assert not source_reply_supports_branch('current_enrollment', 'no', [])
    segments = source(['Are you enrolled in a debt relief program?', 'How much credit card debt do you have?'])
    supplied = dict(value='no', evidence=[dict(segment_index=i, excerpt=t['text']) for i,t in enumerate(segments)])
    branch = validate_debt_branch_answers({'current_enrollment': supplied}, segments, 30)['current_enrollment']
    assert branch['value'] == 'unknown'


@pytest.mark.parametrize('roles,same_voice,expected', [
    (['agent', 'homeowner'], False, 'no'),
    (['agent', 'homeowner'], True, 'unknown'),
    (['unknown', 'unknown'], False, 'unknown'),
])
def test_ordinary_multiword_customer_answer_needs_source_roles(roles, same_voice, expected):
    segments = source(['Are you enrolled in a debt relief program?', 'I am not currently enrolled in a debt relief program'], roles)
    if same_voice:
        segments[1]['speaker_id'] = segments[0]['speaker_id']
    supplied = dict(value='no', evidence=[dict(segment_index=i, excerpt=t['text']) for i,t in enumerate(segments)])
    branch = validate_debt_branch_answers({'current_enrollment': supplied}, segments, 30)['current_enrollment']
    assert branch['value'] == expected


@pytest.mark.parametrize('criterion_id', ['DEBT_EMAIL', 'DEBT_PAYMENT_STATUS'])
def test_three_point_conflict_keeps_original_model_output(criterion_id):
    item = dict(criterion_id=criterion_id, status='pass', rationale='Original model rationale',
                points=3, points_earned=5, evidence_verified=True)
    finalize_question_credit(item)
    assert item['status'] == 'review_required' and item['points_earned'] is None
    assert item['scoring_conflict']['code'] == 'invalid_earned_points'
    assert item['model_credit']['points_earned'] == 5
    assert item['model_credit']['rationale'] == 'Original model rationale'


def test_legitimate_partial_credit_is_unchanged():
    item = finalize_question_credit(dict(status='pass', points=3, points_earned=1))
    assert item['status'] == 'pass' and item['points_earned'] == 1


def test_short_quote_cannot_cross_recording_or_use_partial_text():
    segments = source(['Yes.', 'Yes.'])
    for entry in [dict(excerpt='Yes.'), dict(segment_index=8, excerpt='Yes.'),
                  dict(segment_index=0, excerpt='Yes.', recording_id='another')]:
        result, error = validate_criterion_evidence(dict(status='pass', evidence=[entry]), segments, 30)
        assert error == 'excerpt_mismatch'


def test_revalidation_keeps_model_review_and_discards_stale_authority():
    segments = source(['Yes.'])
    item, error = validate_criterion_evidence(dict(status='review_required',
        role_authority_status='established', decision_support_status='supported',
        unverified_evidence=[dict(segment_index=0, excerpt='Yes.')],
        evidence_validation_code='excerpt_mismatch', evidence=[dict(segment_index=0, excerpt='Yes.')]), segments, 30)
    assert error is None and item['status'] == 'review_required'
    assert item['role_authority_status'] == 'unresolved'
    assert item['decision_support_status'] == 'unresolved'
    assert 'evidence_validation_code' not in item
    assert 'unverified_evidence' not in item


def test_version_two_credit_contract_fails_closed_for_stale_or_missing_fields():
    from criterion_credit import question_credit
    item = dict(status='pass', points=3, points_earned=1, evidence_contract_version=2,
                role_authority_status='established')
    assert question_credit(item) == ('review_required', None)
    item.update(evidence_location_status='located', evidence_verified=True, decision_support_status='model_decision')
    assert question_credit(item) == ('pass', 1)


def pipeline(monkeypatch, *, missing_answer=False):
    import json
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import metadata, response_for, install_response
    from program_calibration import grade_program_call
    response = response_for(PROFILE)
    body = json.loads(response.choices[0].message.content)
    meta = metadata('DEBT')
    question = dict(text='How much credit card debt do you have?', start=25, end=28,
                    speaker_role='agent', speaker_id='test-agent', ingestion_id=7, recording_id='test-recording')
    meta['timestamp_segments'].append(question)
    card = next(c for c in body['criteria'] if c['criterion_id'] == 'DEBT_CREDIT_CARD_AMOUNT')
    card['evidence'] = [dict(segment_index=1, excerpt=question['text'])]
    if missing_answer:
        body['branch_answers']['current_enrollment'] = dict(value='no', rationale='Agent continued the script',
            evidence=[dict(segment_index=1, excerpt=question['text'])], validation_status='verified')
        for c in body['criteria']:
            if c['criterion_id'] in {'DEBT_ENROLLED_PROVIDER', 'DEBT_COMPARE_INTEREST', 'DEBT_MONTHS_BEHIND'}:
                c.update(status='not_applicable', evidence=[], rationale='Saved skip path')
    response.choices[0].message.content = json.dumps(body)
    install_response(monkeypatch, response)
    return grade_program_call(' '.join(s['text'] for s in meta['timestamp_segments']), meta)


def test_unknown_enrollment_reassesses_passes_and_exclusions_without_blocking_independent_rules(monkeypatch):
    result = pipeline(monkeypatch, missing_answer=True)
    by_id = {c['criterion_id']: c for c in result['criteria']}
    assert result['branch_answers']['current_enrollment']['value'] == 'unknown'
    for key in ['DEBT_BRANCH_ACCURACY', 'DEBT_ENROLLED_PROVIDER', 'DEBT_COMPARE_INTEREST', 'DEBT_MONTHS_BEHIND', 'DEBT_CREDIT_CARD_AMOUNT']:
        assert by_id[key]['status'] == 'review_required'
        assert by_id[key]['points_earned'] is None
    assert by_id['DEBT_CREDIT_CARD_AMOUNT']['evidence_location_status'] == 'located'
    assert by_id['DEBT_RECORDED_LINE']['status'] == 'pass'
    assert by_id['DEBT_SAVINGS_TIMELINE']['status'] == 'not_applicable'
    assert result['score'] is None


def test_debt_amount_rule_requires_asking_and_separately_established_applicability(monkeypatch):
    result = pipeline(monkeypatch)
    card = next(c for c in result['criteria'] if c['criterion_id'] == 'DEBT_CREDIT_CARD_AMOUNT')
    assert card['status'] == 'pass'
    assert card['evidence'][0]['excerpt'] == 'How much credit card debt do you have?'
    assert 'ask how much' in card['program_rule']
    assert result['branch_answers']['current_enrollment']['value'] == 'no'


def test_weight_prompt_and_provenance_survive_persistence(monkeypatch, tmp_path):
    import json
    import db
    from calibration_profiles.debt import PROFILE
    from program_calibration import _prompt
    prompt = _prompt(PROFILE, 'Synthetic source', {'timestamp_segments': source(['Synthetic source'])}, 'COMPLETE_CALL')
    assert f'Version: {PROFILE.version}' in prompt
    for criterion in PROFILE.criteria:
        assert f'- {criterion.criterion_id} [{criterion.severity}]\n  Points weight: {criterion.points}\n' in prompt
    result = pipeline(monkeypatch, missing_answer=True)
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'contract.db')
    db.init_db()
    conn = db.get_connection()
    try:
        db.save_evaluation(conn, 'synthetic-contract', {}, 'Synthetic source', result)
        conn.commit()
        row = conn.execute("SELECT grading_json,qa_score,overall_status,rubric_version FROM CallEvaluations WHERE call_uuid='synthetic-contract'").fetchone()
        saved = json.loads(row['grading_json'])
        assert saved['rubric_version'] == saved['calibration_version'] == PROFILE.version == row['rubric_version']
        assert saved['criteria'] == result['criteria']
        assert saved['criteria'][0]['weight_provenance']['calibration_version'] == PROFILE.version
        assert row['qa_score'] is None and row['overall_status'] == 'REVIEW_REQUIRED'
    finally:
        conn.close()


def test_source_explicitly_denied_authority_cannot_gain_points():
    segments = source(['The complete source quotation'], ['agent'])
    segments[0]['contextual_role'] = {'grading_authorized': False}
    result, error = validate_criterion_evidence(dict(status='pass', evidence=[dict(segment_index=0, excerpt=segments[0]['text'])]), segments, 30)
    assert error is None and result['evidence_verified']
    assert result['status'] == 'review_required' and result['role_authority_status'] == 'unresolved'


def test_review_flag_cannot_override_an_explicit_source_authority_denial():
    segments = source(['Are you enrolled in a debt relief program?', 'No.'], ['agent', 'homeowner'])
    for s in segments:
        s['speaker_role_reviewed'] = True
    segments[0]['contextual_role'] = {'grading_authorized': False}
    supplied = dict(value='no', evidence=[dict(segment_index=i, excerpt=s['text']) for i, s in enumerate(segments)])
    answer = validate_debt_branch_answers({'current_enrollment': supplied}, segments, 30)['current_enrollment']
    assert answer['value'] == 'unknown'
