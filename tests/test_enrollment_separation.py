"""Question completion and customer branch facts are separate decisions."""
import copy
import json

import pytest

from program_calibration import score_program_decisions, validate_debt_branch_answers
from debt_branch_evidence import enrollment_question


def source(texts, roles=None, timed=True):
    turns = []
    for i, text in enumerate(texts):
        role = (roles or ['agent', 'customer'])[i % 2]
        turn = dict(text=text, speaker_role=role, speaker_id='a' if role == 'agent' else 'c',
                    ingestion_id=81, recording_id='synthetic', speaker_role_reviewed=True)
        if timed:
            turn.update(start=i*5, end=i*5+3)
        turns.append(turn)
    return turns


def score(turns, status='review_required', points=None, rejected_citation=False):
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for
    raw = json.loads(response_for(PROFILE).choices[0].message.content)
    raw['branch_answers'] = {'current_enrollment': dict(value='unknown', evidence=[])}
    for c in raw['criteria']:
        c.update(status='review_required', evidence=[], points_earned=None)
        if c['criterion_id'] == 'DEBT_CURRENT_ENROLLMENT':
            c.update(status=status, points_earned=points,
                     evidence=[dict(segment_index=0, excerpt=turns[0]['text'])])
            if rejected_citation:
                c['evidence'].append(dict(segment_index=0,excerpt='An invented customer answer'))
    return score_program_decisions(' '.join(t['text'] for t in turns),
        dict(timestamp_segments=turns, transcript_complete=True, transcript_status='completed',
             audio_duration_seconds=300), raw, program='DEBT')


@pytest.mark.parametrize('timed', [True, False])
@pytest.mark.parametrize('status,points', [('review_required', None), ('fail', 0), ('pass', 1)])
def test_supported_question_gets_full_credit_while_enrollment_and_grade_remain_unknown(timed, status, points):
    turns = source(["You're in a debt relief program right now?", 'I would rather discuss that later.'], timed=timed)
    turns[1].update(speaker_role='unknown', contextual_role={'grading_authorized': False})
    original = copy.deepcopy(turns)
    grade = score(turns, status, points)
    target = next(c for c in grade['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert target['status'] == 'pass' and target['points_earned'] == 5
    assert target['model_credit']['status'] == status
    assert target['rule_credit_adjustment']['rule_code'] == 'enrollment_question_asked'
    assert target['evidence'][0]['speaker_role'] == 'agent'
    assert not target['hold_reasons']
    assert grade['branch_answers']['current_enrollment']['value'] == 'unknown'
    assert grade['score'] is None and turns == original
    assert next(c for c in grade['criteria'] if c['criterion_id']=='DEBT_ENROLLED_PROVIDER')['status'] == 'review_required'


@pytest.mark.parametrize('change', [{'speaker_role':'unknown'}, {'speaker_role':'customer'},
    {'contextual_role':{'grading_authorized':False}}, {'speaker_id':'unknown'}])
def test_question_credit_does_not_manufacture_agent_authority(change):
    turns=source(['Are you currently enrolled in a debt relief program?'])
    turns[0].update(change)
    c=next(c for c in score(turns)['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert c['status']=='review_required' and c['points_earned'] is None


def test_question_rule_preserves_original_invalid_credit_conflict():
    turns=source(['Are you currently enrolled in a debt relief program?'])
    c=next(c for c in score(turns,'fail',2)['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert c['status']=='review_required' and c['points_earned'] is None
    assert c['scoring_conflict']['rejected_points']==2


def test_independent_question_repair_archives_prior_rejected_citations():
    turns=source(['Are you currently enrolled in a debt relief program?'])
    c=next(c for c in score(turns,rejected_citation=True)['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert c['status']=='pass' and c['points_earned']==5
    prior=c['model_decision']['evidence_validation']
    assert prior['evidence_validation_code']=='excerpt_mismatch'
    assert prior['unverified_evidence'][0]['excerpt']=='An invented customer answer'


@pytest.mark.parametrize('timed',[True,False])
@pytest.mark.parametrize('reply,value',[("I'm already enrolled in a debt relief program.",'yes'),
    ('I am not currently enrolled in any debt relief program.','no')])
def test_unknown_branch_uses_later_explicit_customer_statement(timed,reply,value):
    turns=source(['Can you explain your situation?',reply],timed=timed)
    answer=validate_debt_branch_answers({'current_enrollment':dict(value='unknown',evidence=[])},turns,30)['current_enrollment']
    assert answer['value']==value and answer['validation_code']=='customer_enrollment_context'
    assert answer['evidence'][0]['speaker_role']=='customer'
    if not timed:
        assert 'start_seconds' not in answer['evidence'][0]


@pytest.mark.parametrize('timed',[True,False])
def test_existing_program_before_first_payment_can_establish_enrollment(timed):
    turns=source(["How much do you have left unsettled in your program?",
                  "Well, it hasn't started yet. I haven't made my first payment on it."],timed=timed)
    answer=validate_debt_branch_answers({},turns,30)['current_enrollment']
    assert answer['value']=='yes'
    assert len(answer['evidence'])==2


@pytest.mark.parametrize('change', [{'speaker_role':'unknown'}, {'speaker_role':'agent'},
    {'contextual_role':{'grading_authorized':False}}, {'recording_id':'other'},
    {'ingestion_id':82}, {'speaker_id':'a'}, {'start':50,'end':53}])
def test_context_does_not_cross_roles_sources_or_long_gaps(change):
    turns=source(['How much do you have left unsettled in your program?',
                  "It hasn't started yet. I haven't made a payment on it."])
    turns[1].update(change)
    assert validate_debt_branch_answers({},turns,100)['current_enrollment']['value']=='unknown'


@pytest.mark.parametrize('reply', ['I might enroll in a debt relief program.',
    'I enrolled years ago but left that program.', "It hasn't started yet.",
    'I will talk to your specialist.', 'Yes.'])
def test_future_historical_ambiguous_or_transfer_context_cannot_establish_enrollment(reply):
    turns=source(['I will transfer you to a specialist.',reply])
    assert validate_debt_branch_answers({},turns,30)['current_enrollment']['value']=='unknown'


def test_conflicting_customer_enrollment_facts_remain_unknown():
    turns=source(['I am enrolled in a debt relief program.',
                  'I am not currently enrolled in any debt relief program.'],roles=['customer','customer'])
    answer=validate_debt_branch_answers({},turns,30)['current_enrollment']
    assert answer['value']=='unknown' and answer['validation_code']=='conflicting_customer_enrollment_context'


def test_agent_assertion_is_not_a_question():
    assert not enrollment_question('You are in a debt relief program right now.')
    assert not enrollment_question('I will transfer you to another debt relief program.')


@pytest.mark.parametrize('declared', ['yes', 'no', 'unknown'])
def test_selected_model_citation_cannot_hide_conflicting_customer_context(declared):
    turns=source(['I am enrolled in a debt relief program.',
                  'I am not currently enrolled in any debt relief program.'],roles=['customer','customer'])
    i=0 if declared=='yes' else 1
    answer=validate_debt_branch_answers({'current_enrollment':dict(value=declared,evidence=[
        dict(segment_index=i,excerpt=turns[i]['text'])])},turns,30)['current_enrollment']
    assert answer['value']=='unknown' and answer['validation_code']=='conflicting_customer_enrollment_context'


def test_explicit_declared_answer_does_not_repair_rejected_source_constraints():
    turns=source(['I am enrolled in a debt relief program.'],roles=['customer'])
    answer=validate_debt_branch_answers({'current_enrollment':dict(value='yes',evidence=[
        dict(segment_index=0,excerpt=turns[0]['text'],recording_id='wrong')])},turns,30)['current_enrollment']
    assert answer['value']=='unknown'


@pytest.mark.parametrize('statement,enrollment,excluded', [
    ("I'm already enrolled in a debt relief program.", 'yes', 'DEBT_CREDIT_CARD_AMOUNT'),
    ('I am not currently enrolled in any debt relief program.', 'no', 'DEBT_ENROLLED_PROVIDER')])
def test_question_credit_and_context_select_applicability_independently(statement,enrollment,excluded):
    turns=source(["You're in a debt relief program right now?", statement])
    grade=score(turns,'fail',0)
    by_id={c['criterion_id']:c for c in grade['criteria']}
    assert by_id['DEBT_CURRENT_ENROLLMENT']['points_earned']==5
    assert grade['branch_answers']['current_enrollment']['value']==enrollment
    assert by_id[excluded]['status']=='not_applicable'
    assert grade['score'] is None  # Other unanswered requirements stay pending.
