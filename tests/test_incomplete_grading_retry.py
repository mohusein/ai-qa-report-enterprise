"""An incomplete targeted retry cannot discard findings or invent a decision."""
import copy
import json

import pytest

import program_calibration as grading
from calibration_profiles import PROFILES
from test_grading_recovery_contract import install, meta, payload


def setup_retry(program='VA'):
    first = payload(program)
    targets = [item['criterion_id'] for item in first['criteria'][:2]]
    for item in first['criteria'][:2]:
        item.update(status='review_required', points_earned=None, rationale='Unresolved decision')
    repaired = {**first['criteria'][1], 'status': 'pass', 'points_earned': PROFILES[program].criteria[1].points,
                'rationale': 'Supported repair'}
    second = {'criteria': [repaired], 'branch_answers': first['branch_answers']}
    return first, second, targets


def test_missing_retry_target_remains_pending_and_other_findings_survive(monkeypatch):
    monkeypatch.setattr(grading, 'QA_PROVIDER', 'openai')
    first, second, targets = setup_retry()
    preserved = first['criteria'][2]
    second['criteria'].append({**preserved, 'status': 'fail', 'points_earned': 0,
                               'rationale': 'Unrequested replacement must be ignored'})
    context = meta()
    originals = copy.deepcopy((first, second, context))
    requests = install(monkeypatch, [first, second])
    result = grading.grade_program_call('a complete connected conversation', context, forced_program='VA')
    assert len(requests) == 2 and (first, second, context) == originals
    assert len(result['criteria']) == len(PROFILES['VA'].criteria)
    items = {item['criterion_id']: item for item in result['criteria']}
    missing = items[targets[0]]
    assert missing['status'] == 'review_required' and missing['points_earned'] is None
    assert missing['evidence'] == [] and missing['evidence_verified'] is False
    assert missing['response_repair']['code'] == 'missing_requested_criterion'
    previous = missing['response_repair']['previous_model_decision']
    assert {key: previous[key] for key in first['criteria'][0]} == first['criteria'][0]
    assert previous['model_credit'] == {key: first['criteria'][0].get(key)
                                       for key in ('status', 'rationale', 'points_earned')}
    assert 'omitted' in missing['rationale']
    assert items[targets[1]]['status'] == 'pass'
    assert items[preserved['criterion_id']]['rationale'] == preserved['rationale']
    assert result['score'] is None and result['overall_status'] == 'REVIEW_REQUIRED'
    schema = requests[1]['response_format']['json_schema']['schema']
    ids = {shape['properties']['criterion_id']['enum'][0]
           for shape in schema['properties']['criteria']['items']['anyOf']}
    assert ids == set(targets)


@pytest.mark.parametrize('invalid', ['quote', 'points'])
def test_present_repair_still_requires_valid_evidence_and_points(monkeypatch, invalid):
    first, second, targets = setup_retry()
    if invalid == 'quote':
        second['criteria'][0]['evidence'] = 'Invented words absent from the source'
    else:
        second['criteria'][0]['points_earned'] = 999
    requests = install(monkeypatch, [first, second])
    result = grading.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(requests) == 2 and result['score'] is None
    for item in result['criteria']:
        if item['criterion_id'] in targets:
            assert item['status'] == 'review_required' and item['points_earned'] is None


def test_empty_targeted_retry_does_not_approve_or_drop_any_requested_criterion(monkeypatch):
    first, _, targets = setup_retry()
    requests = install(monkeypatch, [first, {'criteria': []}])
    result = grading.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(requests) == 2 and result['score'] is None
    assert all(item['status'] == 'review_required' and item['points_earned'] is None
               for item in result['criteria'] if item['criterion_id'] in targets)


@pytest.mark.parametrize('kind', ['unknown', 'duplicate_target', 'duplicate_untargeted', 'non_object', 'invalid_id'])
def test_structurally_invalid_retry_is_rejected(monkeypatch, kind):
    first, second, _ = setup_retry()
    if kind == 'unknown':
        second['criteria'].append({'criterion_id': 'INVENTED'})
    elif kind == 'duplicate_target':
        second['criteria'].append(copy.deepcopy(second['criteria'][0]))
    elif kind == 'duplicate_untargeted':
        second['criteria'].extend([first['criteria'][2], first['criteria'][2]])
    elif kind == 'non_object':
        second['criteria'].append('invalid')
    else:
        second['criteria'].append({'criterion_id': None})
    requests = install(monkeypatch, [first, second])
    with pytest.raises(ValueError):
        grading.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(requests) == 2


def test_initial_incomplete_response_still_requires_complete_retry(monkeypatch):
    first = payload('VA')
    first['criteria'].pop()
    requests = install(monkeypatch, [first, first])
    with pytest.raises(ValueError, match='Missing criteria'):
        grading.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(requests) == 2


def test_missing_credit_card_decision_never_receives_points(monkeypatch):
    first = payload()
    target = next(x for x in first['criteria'] if x['criterion_id'] == 'DEBT_CREDIT_CARD_AMOUNT')
    target.update(status='review_required', points_earned=None, evidence=[], rationale='Debt proof pending')
    second = {**first, 'criteria': [x for x in first['criteria'] if x is not target]}
    context = meta()
    original = copy.deepcopy(context)
    requests = install(monkeypatch, [first, second])
    result = grading.grade_program_call('a complete connected conversation', context, forced_program='DEBT')
    item = next(x for x in result['criteria'] if x['criterion_id'] == 'DEBT_CREDIT_CARD_AMOUNT')
    assert len(requests) == 2 and context == original
    assert len(result['criteria']) == 18
    assert item['status'] == 'review_required' and item['points_earned'] is None
    assert item['response_repair']['code'] == 'missing_requested_criterion'
    assert result['score'] is None
