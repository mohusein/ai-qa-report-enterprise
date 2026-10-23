import json
from types import SimpleNamespace

import pytest

from calibration_profiles import PROFILES
from grading_contract import response_format
import program_calibration as calibration
from transcript_segments import canonicalize_segments


def test_strict_schema_restricts_profile_ids_and_statuses():
    for profile in PROFILES.values():
        fmt = response_format(profile)
        assert fmt['json_schema']['strict'] is True
        schema = fmt['json_schema']['schema']
        item = schema['properties']['criteria']['items']
        assert {shape['properties']['criterion_id']['enum'][0] for shape in item['anyOf']} == {c.criterion_id for c in profile.criteria}
        assert set(schema['required']) == set(schema['properties'])
        assert all(shape['additionalProperties'] is False for shape in item['anyOf'])


@pytest.mark.parametrize('flag', [True, False, 'true', 1, None])
def test_normalizer_preserves_only_an_explicit_boolean_review(flag):
    source = dict(text='This call is being recorded', start=0, end=2,
                  speaker_role='agent', speaker_id='a', speaker_role_reviewed=flag)
    assert canonicalize_segments([source])[0]['speaker_role_reviewed'] is (flag is True)
    assert source['speaker_role_reviewed'] == flag


def install(monkeypatch, payloads):
    requests=[]
    def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payloads.pop(0))))])
    monkeypatch.setattr(calibration,'get_openai_client',lambda:SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setattr(calibration,'detect_call_end',lambda *args: {})
    return requests


def payload(program='DEBT'):
    return {'criteria':[dict(criterion_id=c.criterion_id,status='pass',
            evidence=([{'excerpt': "You're still living in New York, correct?", 'segment_index':1},
                       {'excerpt':'Yes.', 'segment_index':2}] if c.criterion_id=='DEBT_STATE_VERIFIED' else
                      'A complete connected customer conversation'),rationale='Supported classification') for c in PROFILES[program].criteria],
            'branch_answers': {'current_enrollment':{'value':'no','evidence':'I am not currently enrolled in a debt relief program'},
                               'payment_status':{'value':'current','evidence':'I am current on my payments'}},'summary':'test'}


def meta():
    return {'audio_duration_seconds':30,'duration':30,'transcript_complete':True,'transcript_status':'completed',
            'timestamp_segments':[dict(text='A complete connected customer conversation. I am not currently enrolled in a debt relief program. I am current on my payments.', start=1,end=20,speaker_role='customer'),
                dict(text="You're still living in New York, correct?",start=21,end=24,speaker_role='agent',speaker_id='a',recording_id='fixture',ingestion_id=1),
                dict(text='Yes.',start=25,end=26,speaker_role='customer',speaker_id='c',recording_id='fixture',ingestion_id=1)]}


def test_verified_branch_excludes_unresolved_inapplicable_criteria_without_inventing_evidence(monkeypatch):
    value=payload()
    excluded={'DEBT_ENROLLED_PROVIDER','DEBT_COMPARE_INTEREST','DEBT_ENROLLED_UNSETTLED_AMOUNT','DEBT_MONTHS_BEHIND'}
    for c in value['criteria']:
        if c['criterion_id'] in excluded:
            c.update(status='review_required',evidence=[],rationale='model did not establish applicability')
    install(monkeypatch,[value,value])
    result=calibration.grade_program_call('a complete connected conversation',meta(),forced_program='DEBT')
    assert result['overall_status']=='PASS'
    for c in result['criteria']:
        if c['criterion_id'] in excluded:
            assert c['status']=='not_applicable' and c['evidence_verified'] is False
            assert c['applicability_proof']['current_enrollment']['value']=='no'


def test_unknown_branch_does_not_gain_exclusions(monkeypatch):
    value=payload();value['branch_answers']={}
    install(monkeypatch,[value,value])
    result=calibration.grade_program_call('a complete connected conversation',meta(),forced_program='DEBT')
    assert result['score'] is None and result['overall_status']=='REVIEW_REQUIRED'
    assert next(c for c in result['criteria'] if c['criterion_id']=='DEBT_ENROLLED_PROVIDER')['status']=='review_required'


def test_targeted_reassessment_does_not_overwrite_valid_criteria(monkeypatch):
    first=payload('VA')
    target=first['criteria'][0]['criterion_id']
    preserved=first['criteria'][1]['criterion_id']
    first['criteria'][0].update(status='review_required',evidence=[],rationale='missing exact quote')
    second={'criteria':[dict(criterion_id=target,status='pass',evidence='A complete connected customer conversation',rationale='located source')],
            'branch_answers':{},'summary':'repair'}
    requests=install(monkeypatch,[first,second])
    result=calibration.grade_program_call('a complete connected conversation',meta(),forced_program='VA')
    assert result['overall_status']=='PASS' and len(requests)==2
    assert next(c for c in result['criteria'] if c['criterion_id']==preserved)['rationale']=='Supported classification'
    assert 'Reassess only' in requests[1]['messages'][-1]['content']


def test_second_model_agreement_does_not_approve_unverifiable_evidence(monkeypatch):
    first=payload('VA')
    first['criteria'][0]['evidence']='fabricated words that never occurred'
    install(monkeypatch,[first,first])
    result=calibration.grade_program_call('a complete connected conversation',meta(),forced_program='VA')
    assert result['score'] is None and result['overall_status']=='REVIEW_REQUIRED'
