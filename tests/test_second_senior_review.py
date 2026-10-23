"""Repeat-review and current-main compatibility regressions, all synthetic."""
import copy
import json

import pytest

from evidence_timestamps import validate_criterion_evidence


@pytest.mark.parametrize('timed', [True, False])
def test_partial_revalidation_keeps_rejected_citations_and_hold(timed):
    source = dict(text='This is a synthetic source statement', speaker_role='agent', speaker_id='a', ingestion_id=71)
    if timed:
        source.update(start=0, end=3)
    raw = dict(status='pass', evidence=[dict(segment_index=0, excerpt=source['text']),
        dict(segment_index=0, excerpt='This citation is completely invented')])
    first, error = validate_criterion_evidence(raw, [source], 30)
    assert error == 'excerpt_mismatch' and len(first['evidence']) == 1
    second, error = validate_criterion_evidence(first, [source], 30)
    assert error == 'excerpt_mismatch'
    assert second['evidence_location_status'] == 'partial' and second['evidence_verified'] is False
    assert second['unverified_evidence'] == first['unverified_evidence']
    assert any(h['code'] == 'quote_location_mismatch' for h in second['hold_reasons'])


def test_combined_quote_keeps_explicit_recording_constraint_when_split():
    from test_senior_evidence_regressions import turns
    source = turns()
    raw = dict(status='pass', evidence=[dict(excerpt=' '.join(s['text'] for s in source), recording_id='wrong')])
    result, error = validate_criterion_evidence(raw, source, 30)
    assert error == 'excerpt_mismatch' and result['status'] == 'review_required'


def email_grade(status, points):
    from calibration_profiles.debt import PROFILE
    from program_calibration import score_program_decisions
    from test_program_calibrations import metadata, response_for
    context = metadata('DEBT')
    context.update(transcript_complete=True, transcript_status='completed')
    context['timestamp_segments'][0].update(speaker_role_reviewed=True, recording_id='r')
    request = dict(text='Would you like to provide an email address at this time?',
        start=25, end=28, speaker_role='agent', speaker_id='a', speaker_role_reviewed=True,
        ingestion_id=7, recording_id='r')
    context['timestamp_segments'].append(request)
    raw = json.loads(response_for(PROFILE).choices[0].message.content)
    target = next(c for c in raw['criteria'] if c['criterion_id'] == 'DEBT_EMAIL')
    target.update(status=status, points_earned=points, evidence=[dict(segment_index=1, excerpt=request['text'])])
    grade = score_program_decisions(' '.join(s['text'] for s in context['timestamp_segments']), context, raw, program='DEBT')
    return next(c for c in grade['criteria'] if c['criterion_id'] == 'DEBT_EMAIL')


def test_independently_supported_rule_recalculates_valid_fail_zero_with_audit():
    result = email_grade('fail', 0)
    assert result['status'] == 'pass' and result['points_earned'] == 3
    assert result['model_credit']['status'] == 'fail' and result['model_credit']['points_earned'] == 0
    assert result['rule_credit_adjustment']['original_points_earned'] == 0
    assert result['rule_credit_adjustment']['rule_code'] == 'email_request_after_branch'
    assert 'scoring_conflict' not in result


def test_rule_repair_keeps_original_invalid_credit_unresolved():
    result = email_grade('fail', 1)
    assert result['status'] == 'review_required' and result['points_earned'] is None
    assert result['scoring_conflict']['rejected_status'] == 'fail'
    assert 'rule_credit_adjustment' not in result


def test_rule_preserves_valid_partial_credit():
    result = email_grade('pass', 1)
    assert result['status'] == 'pass' and result['points_earned'] == 1
    assert 'rule_credit_adjustment' not in result


def test_explicit_local_adjudication_has_fresh_credit_with_previous_conflict_archived():
    from calibration_profiles.debt import PROFILE
    from scripts.replay_local_transcript_review import reviewed_decisions
    from program_calibration import score_program_decisions
    from test_local_transcript_review import source_fixture
    snapshot, review = source_fixture()
    grade = snapshot['evaluation']['grading_json']
    target = next(c for c in grade['criteria'] if c['criterion_id'] == 'DEBT_PAYMENT_STATUS')
    target.update(model_credit=dict(status='pass', points_earned=5, rationale='Original model credit'),
        scoring_conflict=dict(code='invalid_earned_points', rejected_status='pass', rejected_points=5),
        hold_reasons=[dict(code='credit_conflict', message='Original conflict')])
    original = copy.deepcopy(snapshot)
    _, raw, context = reviewed_decisions(snapshot, review, PROFILE)
    assert snapshot == original
    result = score_program_decisions(context['timestamp_segments'][0]['text'], context, raw, program='DEBT')
    revised = next(c for c in result['criteria'] if c['criterion_id'] == 'DEBT_PAYMENT_STATUS')
    assert revised['status'] == 'pass' and revised['points_earned'] == 3
    assert revised['prior_credit']['model_credit']['points_earned'] == 5
    assert revised['local_adjudication']['source_segment_indexes'] == [0]


def test_transcript_only_optional_clock_path_cannot_hide_duplicate_source_text():
    source = [dict(text='A synthetic duplicate statement', start=1, end=3, speaker_role='agent', speaker_id='a', ingestion_id=71),
              dict(text='A synthetic duplicate statement', speaker_role='agent', speaker_id='a', ingestion_id=71)]
    raw = dict(status='pass', evidence=[dict(excerpt=source[0]['text']), dict(excerpt='An invented additional quote')])
    result, error = validate_criterion_evidence(raw, source, 30)
    assert error == 'excerpt_mismatch' and result['evidence'] == []


def test_standard_transfer_consumes_authority_contract_without_awarding_from_text_alone():
    from engine import standard_transfer_scoring
    quote = 'Hi specialist I have the customer on the line'
    result = standard_transfer_scoring(
        {'criteria': [dict(key='program_overview', status='pass', evidence_verified=True)]},
        True, quote, quote, [dict(text=quote)],
    )
    transfer = result['criteria'][0]
    assert transfer['evidence_verified'] is True and transfer['timestamp_evidence']
    assert transfer['role_authority_status'] == 'unresolved'
    assert transfer['points_earned'] is None and result['score'] is None
