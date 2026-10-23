"""Senior-review regressions for whole-source enrollment facts and repair audit."""
import copy
import json

import pytest

from program_calibration import validate_debt_branch_answers, score_program_decisions


def source(text, question=False, timed=True):
    rows=[]
    if question:
        rows.append(dict(text='Are you currently enrolled in a debt relief program?',speaker_role='agent',speaker_id='a'))
    rows.append(dict(text=text,speaker_role='customer',speaker_id='c'))
    for i,row in enumerate(rows):
        row.update(ingestion_id=101,recording_id='synthetic',speaker_role_reviewed=True)
        if timed:
            row.update(start=i*5,end=i*5+3)
    return rows


@pytest.mark.parametrize('question',[True,False])
@pytest.mark.parametrize('declared',[None,'unknown','yes'])
@pytest.mark.parametrize('excerpt',['I am enrolled in a debt relief program?', 'I am enrolled in a debt relief program'])
def test_customer_question_cannot_become_enrollment_fact(question,declared,excerpt):
    segments=source('I am enrolled in a debt relief program?',question)
    raw={} if declared is None else {'current_enrollment':dict(value=declared,evidence=[
        dict(segment_index=len(segments)-1,excerpt=excerpt)])}
    assert validate_debt_branch_answers(raw,segments,30)['current_enrollment']['value']=='unknown'


@pytest.mark.parametrize('timed',[True,False])
@pytest.mark.parametrize('indexed',[True,False])
@pytest.mark.parametrize('text',[
    'I am enrolled in a debt relief program if I accept their offer, but I have not accepted it.',
    'I am enrolled in a debt relief program. If I accept their offer.',
    'I am enrolled in a debt relief program. Actually I have not accepted their offer.',
    'I am enrolled in a debt relief program. I am not currently enrolled in any debt relief program.',
])
def test_selected_declaration_cannot_drop_source_qualification(timed,indexed,text):
    segments=source(text,timed=timed)
    quote=dict(excerpt='I am enrolled in a debt relief program')
    if indexed:
        quote['segment_index']=0
    result=validate_debt_branch_answers({'current_enrollment':dict(value='yes',evidence=[quote])},segments,30)['current_enrollment']
    assert result['value']=='unknown'


@pytest.mark.parametrize('declared',[None,'yes'])
def test_unqualified_complete_sentence_in_longer_source_remains_supported(declared):
    segments=source('Here is my situation. I am enrolled in a debt relief program. I am behind on my payments.')
    raw={} if declared is None else {'current_enrollment':dict(value=declared,evidence=[
        dict(segment_index=0,excerpt='I am enrolled in a debt relief program')])}
    result=validate_debt_branch_answers(raw,segments,30)['current_enrollment']
    assert result['value']=='yes'


@pytest.mark.parametrize('rejected',[False,True])
def test_repeated_scoring_preserves_original_question_repair_audit(rejected):
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for
    segments=source('No.',question=True)
    raw=json.loads(response_for(PROFILE).choices[0].message.content)
    raw['branch_answers']={}
    target=next(c for c in raw['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    target.update(status='fail',points_earned=0,evidence=[],evidence_type='ABSENCE')
    if rejected:
        target.update(evidence=[dict(segment_index=0,excerpt='An invented source citation')],evidence_type='PRESENT')
    meta=dict(timestamp_segments=segments,transcript_complete=True,transcript_status='completed',audio_duration_seconds=30)
    transcript=' '.join(s['text'] for s in segments)
    first=score_program_decisions(transcript,meta,raw,program='DEBT')
    saved=next(c for c in first['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
    assert saved['model_decision']['evidence_validation']['evidence_validation_code']==('excerpt_mismatch' if rejected else 'unverified_omission')
    for _ in range(3):
        previous=first
        original=copy.deepcopy(previous)
        first=score_program_decisions(transcript,meta,previous,program='DEBT')
        assert previous==original
        result=next(c for c in first['criteria'] if c['criterion_id']=='DEBT_CURRENT_ENROLLMENT')
        assert result['status']=='pass' and result['points_earned']==5
        assert result['model_decision']==saved['model_decision']
        assert result['model_credit']==saved['model_credit']


@pytest.mark.parametrize('timed',[True,False])
@pytest.mark.parametrize('indexed',[True,False])
def test_whole_source_check_preserves_supported_split_customer_statement(timed,indexed):
    segments=source('I am enrolled in',timed=timed)
    segments.append({**segments[0], 'text':'a debt relief program.'})
    if timed:
        segments[1].update(start=5,end=8)
    quote=dict(excerpt='I am enrolled in a debt relief program')
    if indexed:
        quote['segment_index']=0
    result=validate_debt_branch_answers({'current_enrollment':dict(value='yes',evidence=[quote])},segments,30)['current_enrollment']
    assert result['value']=='yes'
