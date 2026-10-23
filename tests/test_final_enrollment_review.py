"""Synthetic regressions from the final enrollment separation review."""
import pytest

from program_calibration import validate_debt_branch_answers


def turns(reverse=False):
    source = [dict(text='Are you currently enrolled in a debt relief program?',
                   speaker_role='agent', speaker_id='a'),
              dict(text='No.', speaker_role='customer', speaker_id='c'),
              dict(text='I am enrolled in a debt relief program.', speaker_role='customer', speaker_id='c')]
    if reverse:
        source = source[-1:] + source[:-1]
    return [{**s, 'start':i*5, 'end':i*5+3, 'ingestion_id':81,
             'recording_id':'synthetic', 'speaker_role_reviewed':True} for i,s in enumerate(source)]


@pytest.mark.parametrize('reverse',[True,False])
@pytest.mark.parametrize('declared',[None,'unknown','yes','no'])
def test_reviewed_short_answer_participates_in_all_enrollment_conflict_checks(reverse,declared):
    source=turns(reverse)
    long_index=0 if reverse else 2
    question_index=1 if reverse else 0
    indexes=[question_index,question_index+1] if declared=='no' else [long_index]
    raw={} if declared is None else {'current_enrollment':dict(value=declared,evidence=[
        dict(segment_index=i,excerpt=source[i]['text']) for i in indexes])}
    result=validate_debt_branch_answers(raw,source,30)['current_enrollment']
    assert result['value']=='unknown'
    assert result['validation_code']=='conflicting_customer_enrollment_context'
    assert result['evidence']==[]
    assert any(q['excerpt']=='No.' for q in result['conflicting_customer_evidence'])


@pytest.mark.parametrize('change',[
    {'speaker_role_reviewed':False}, {'speaker_role':'unknown'}, {'speaker_id':'a'},
    {'recording_id':'different'}, {'ingestion_id':82},
    {'contextual_role':{'grading_authorized':False}}, {'start':40,'end':43},
])
def test_invalid_short_exchange_cannot_manufacture_conflicting_customer_fact(change):
    source=turns()
    source[1].update(change)
    result=validate_debt_branch_answers({},source,100)['current_enrollment']
    assert result['value']=='yes' and result['validation_status']=='verified'


def test_reviewed_short_answer_without_conflict_establishes_branch():
    source=turns()[:2]
    result=validate_debt_branch_answers({},source,30)['current_enrollment']
    assert result['value']=='no'
    assert result['evidence'][0]['question_context']['speaker_role']=='agent'


def test_unreviewed_short_reply_does_not_gain_authority_in_fallback():
    source=turns()[:2]
    source[1]['speaker_role_reviewed']=False
    assert validate_debt_branch_answers({},source,30)['current_enrollment']['value']=='unknown'


@pytest.mark.parametrize('timed',[True,False])
@pytest.mark.parametrize('status,points',[('fail',0),('review_required',None)])
def test_question_credit_uses_authorized_split_question(timed,status,points):
    from test_enrollment_separation import source, score
    segments=source(['Are you currently enrolled in','a debt relief program?'],roles=['agent','agent'],timed=timed)
    grade=score(segments,status,points)
    criterion=next(c for c in grade['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert criterion['status']=='pass' and criterion['points_earned']==5
    assert criterion['evidence'][0]['end_segment_index']==1
    assert criterion['model_credit']['status']==status
    assert grade['branch_answers']['current_enrollment']['value']=='unknown'


@pytest.mark.parametrize('change',[
    {'speaker_role':'customer'}, {'speaker_role':'unknown'}, {'speaker_id':'b'},
    {'recording_id':'other'}, {'ingestion_id':82},
    {'contextual_role':{'grading_authorized':False}}, {'start':40,'end':43},
])
def test_split_question_credit_enforces_every_contributing_turn(change):
    from test_enrollment_separation import source, score
    segments=source(['Are you currently enrolled in','a debt relief program?'],roles=['agent','agent'])
    segments[1].update(change)
    criterion=next(c for c in score(segments)['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert criterion['status']=='review_required' and criterion['points_earned'] is None
