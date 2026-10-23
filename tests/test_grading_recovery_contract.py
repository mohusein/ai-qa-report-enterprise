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
            evidence='A complete connected customer conversation',rationale='Supported classification') for c in PROFILES[program].criteria],
            'branch_answers': {'current_enrollment':{'value':'no','evidence':'I am not currently enrolled in a debt relief program'},
                               'payment_status':{'value':'current','evidence':'I am current on my payments'}},'summary':'test'}


def meta():
    return {'audio_duration_seconds':30,'duration':30,'transcript_complete':True,'transcript_status':'completed',
            'timestamp_segments':[dict(text='A complete connected customer conversation. I am not currently enrolled in a debt relief program. I am current on my payments.', start=1,end=20,speaker_role='customer')]}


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


def test_optional_repair_budget_keeps_first_response_and_audits_usage(monkeypatch):
    import engine
    import grading_budget
    first = payload('VA')
    held = first['criteria'][0]['criterion_id']
    first['criteria'][0].update(status='review_required', evidence=[], rationale='No source proof')
    requests = install(monkeypatch, [first])
    recorded = []
    monkeypatch.setattr(grading_budget, 'can_request', lambda options: False)
    monkeypatch.setattr(engine, 'record_provider_usage', lambda response, metadata: recorded.append(response))
    result = calibration.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert len(requests) == len(recorded) == 1
    assert result['score'] is None and result['overall_status'] == 'REVIEW_REQUIRED'
    assert next(c for c in result['criteria'] if c['criterion_id'] == held)['status'] == 'review_required'
    assert next(c for c in result['criteria'] if c['criterion_id'] != held)['rationale'] == 'Supported classification'


def test_each_successful_response_is_recorded_before_invalid_json_repair(monkeypatch):
    import engine
    recorded = []
    value = payload('VA')
    responses = [SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='invalid JSON'))]),
                 SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(value)))])]
    expected = list(responses)
    monkeypatch.setattr(calibration, 'get_openai_client', lambda: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=lambda **options: responses.pop(0)))))
    monkeypatch.setattr(calibration, 'detect_call_end', lambda *args: {})
    monkeypatch.setattr(engine, 'record_provider_usage', lambda response, metadata: recorded.append(response))
    result = calibration.grade_program_call('a complete connected conversation', meta(), forced_program='VA')
    assert result['overall_status'] == 'PASS'
    assert recorded == expected


def test_prompt_omits_duplicate_word_payload_preserving_turn_text_and_provenance(monkeypatch):
    import copy
    context = meta()
    source = context['timestamp_segments'][0]
    source.update(recording_id='source-recording', ingestion_id=7, speaker_id='customer',
                  speaker_role_reviewed=True,
                  words=[dict(word='redundant-token-' * 100, start=1, end=2)] * 100)
    before = copy.deepcopy(context)
    # Only the redundant per-word payload exceeds this limit.
    monkeypatch.setattr(calibration, 'QA_MAX_TRANSCRIPT_CHARS', 1000)
    prompt = calibration._prompt(PROFILES['VA'], source['text'], context, 'COMPLETE_CALL')
    serialized = prompt.split('\n<timestamped_segments>\n')[1].split('</timestamped_segments>')[0]
    supplied = json.loads(serialized)[0]
    assert supplied == {**{k: v for k, v in source.items() if k != 'words'}, 'segment_index': 0, 'turn_index': 0}
    assert context == before
    source['text'] *= 100
    with pytest.raises(calibration.GradingInputTooLargeError):
        calibration._prompt(PROFILES['VA'], source['text'], context, 'COMPLETE_CALL')


@pytest.mark.parametrize('status', ['pass', 'partial', 'fail', 'not_applicable', 'review_required'])
def test_branch_hold_preserves_first_supplied_status_and_evidence_across_replay(status):
    import copy
    raw = payload()
    raw['branch_answers'] = {}
    original = next(c for c in raw['criteria'] if c['criterion_id'] == 'DEBT_ENROLLED_PROVIDER')
    original.update(status=status, evidence=[{'excerpt': 'A complete connected customer conversation', 'segment_index': 0}])
    before = copy.deepcopy(raw)
    result = calibration.score_program_decisions('', meta(), raw, program='DEBT')
    held = next(c for c in result['criteria'] if c['criterion_id'] == original['criterion_id'])
    assert result['overall_status'] == 'REVIEW_REQUIRED' and result['score'] is None
    assert held['status'] == 'review_required' and held['evidence'] == []
    assert held['pre_validation_status'] == status
    assert held['original_evidence'] == held['unverified_evidence'] == original['evidence']
    replay = calibration.score_program_decisions('', meta(), result, program='DEBT')
    reheld = next(c for c in replay['criteria'] if c['criterion_id'] == original['criterion_id'])
    assert {k: reheld[k] for k in ('pre_validation_status', 'original_evidence', 'unverified_evidence')} == {
        k: held[k] for k in ('pre_validation_status', 'original_evidence', 'unverified_evidence')}
    assert replay['overall_status'] == 'REVIEW_REQUIRED' and replay['score'] is None
    assert raw == before


def test_branch_hold_retains_earlier_validation_audit_and_never_guesses_invalid_status():
    original = [{'excerpt': 'Earlier source evidence'}]
    current = [{'excerpt': 'Current unverified evidence'}]
    item = dict(status='review_required', evidence=[], pre_validation_status='fail',
                original_evidence=original, unverified_evidence=current)
    held = calibration._branch_hold_audit(item)
    assert held['pre_validation_status'] == 'fail'
    assert held['original_evidence'] == original and held['unverified_evidence'] == current
    invalid = calibration._branch_hold_audit(dict(status='unsupported', evidence=current))
    assert 'pre_validation_status' not in invalid and 'original_evidence' not in invalid
    assert invalid['evidence'] == [] and invalid['unverified_evidence'] == current
