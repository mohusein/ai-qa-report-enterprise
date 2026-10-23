"""Composition regressions for split questions, replies and repaired omissions."""
import copy
import json

import pytest

from program_calibration import validate_debt_branch_answers, score_program_decisions


def source():
    texts=['Are you currently enrolled in', 'a debt relief program?', 'No.',
           'I am enrolled in a debt relief program.']
    return [dict(text=t,start=i*5,end=i*5+3,ingestion_id=91,recording_id='synthetic',
                 speaker_role='agent' if i<2 else 'customer',speaker_id='a' if i<2 else 'c',
                 speaker_role_reviewed=True) for i,t in enumerate(texts)]


@pytest.mark.parametrize('declared',[None,'unknown','yes','no'])
def test_split_question_reply_is_reconciled_with_conflicting_customer_statement(declared):
    segments=source()
    evidence=([dict(turn_index=2,question_turn_index=0,
                    question_excerpt=' '.join(s['text'] for s in segments[:2]),excerpt='No.')]
              if declared=='no' else [dict(segment_index=3,excerpt=segments[3]['text'])])
    raw={} if declared is None else {'current_enrollment':dict(value=declared,evidence=evidence)}
    result=validate_debt_branch_answers(raw,segments,30)['current_enrollment']
    assert result['value']=='unknown' and result['validation_code']=='conflicting_customer_enrollment_context'
    reply=next(q for q in result['conflicting_customer_evidence'] if q['excerpt']=='No.')
    assert reply['question_context']['excerpt']==' '.join(s['text'] for s in segments[:2])


def test_split_reviewed_reply_preserves_indexes_and_survives_branch_revalidation():
    segments=source()[:3]
    first=validate_debt_branch_answers({},segments,30)['current_enrollment']
    assert first['value']=='no'
    assert first['evidence'][0]['question_turn_index']==0
    assert first['evidence'][0]['question_context']['end_segment_index']==1
    second=validate_debt_branch_answers({'current_enrollment':first},segments,30)['current_enrollment']
    assert second['value']=='no' and second['evidence']==first['evidence']


@pytest.mark.parametrize('index,change',[
    (0,{'speaker_role_reviewed':False}),(1,{'speaker_role_reviewed':False}),
    (2,{'speaker_role_reviewed':False}), (0,{'contextual_role':{'grading_authorized':False}}),
    (1,{'grading_authorized':False}), (2,{'grading_authorized':False}),
    (0,{'recording_id':'other'}),(1,{'ingestion_id':92}),
    (1,{'speaker_id':'other'}),(0,{'speaker_id':'c'}),
    (1,{'start':40,'end':43}), (2,{'start':40,'end':43}),
])
def test_every_split_exchange_turn_must_pass_existing_authority_source_and_clock_gates(index,change):
    segments=source()
    segments[index].update(change)
    original=copy.deepcopy(segments)
    result=validate_debt_branch_answers({},segments,100)['current_enrollment']
    assert result['value']=='yes'  # Invalid exchange does not manufacture a No.
    assert segments==original


def test_independent_question_repair_clears_resolved_omission_hold_but_archives_it():
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for
    segments=source()[:2]
    raw=json.loads(response_for(PROFILE).choices[0].message.content)
    raw['branch_answers']={}
    target=next(c for c in raw['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    target.update(status='fail',points_earned=0,evidence=[],evidence_type='ABSENCE')
    grade=score_program_decisions(' '.join(s['text'] for s in segments),
        dict(timestamp_segments=segments,transcript_complete=True,transcript_status='completed',audio_duration_seconds=30),
        raw,program='DEBT')
    result=next(c for c in grade['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert result['status']=='pass' and result['points_earned']==5
    assert result['evidence_type']=='PRESENT' and result['hold_reasons']==[]
    old=result['model_decision']['evidence_validation']
    assert old['evidence_validation_code']=='unverified_omission'
    assert any(h['code']=='omission_coverage' for h in old['hold_reasons'])
