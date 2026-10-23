import copy,json
import pytest
from program_calibration import validate_debt_branch_answers, grade_program_call


def turns(question='Are you currently enrolled in any debt relief program?', reply='No.'):
    return [dict(text=question,start=1,end=4,speaker='Agent',speaker_id='a',speaker_role='agent',speaker_role_reviewed=True,ingestion_id=7,recording_id='r'),
            dict(text=reply,start=5,end=6,speaker='Customer',speaker_id='c',speaker_role='homeowner',speaker_role_reviewed=True,ingestion_id=7,recording_id='r')]


def answer(source, value='unknown'):
    return dict(value=value,evidence=[{'excerpt':s['text'],'segment_index':i} for i,s in enumerate(source)],rationale='Exact cited exchange')


def test_unknown_branch_can_use_exact_independently_reviewed_indexed_exchange():
    source=turns();original=copy.deepcopy(source)
    result=validate_debt_branch_answers({'current_enrollment':answer(source)},source,30)['current_enrollment']
    assert result['value']=='no' and result['validation_code']=='reviewed_branch_exchange'
    assert result['evidence'][0]['start_seconds']==5
    assert result['evidence'][0]['question_context']['start_seconds']==1
    assert source==original


@pytest.mark.parametrize('change',[
    {'speaker_role_reviewed':False},{'speaker_role_reviewed':'true'},
    {'speaker_role':'banker'},{'speaker_id':'a'},{'recording_id':'another'},
    {'ingestion_id':8},{'start':25,'end':26},{'end':5},
])
def test_repair_never_creates_reviewed_identity_or_crosses_sources(change):
    source=turns();source[1].update(change)
    result=validate_debt_branch_answers({'current_enrollment':answer(source)},source,30)['current_enrollment']
    assert result['value']=='unknown' and result['validation_status']=='unresolved'
    assert result['evidence']==[] and result['unverified_evidence']


@pytest.mark.parametrize('question,reply,value',[
    ('Are you not enrolled in a debt relief program?','No.','unknown'),
    ('Are you currently enrolled in any debt relief program?','Maybe, I am not sure.','unknown'),
    ('Are you currently enrolled in any debt relief program?','No.','yes'),
    ('Do you have any credit card debt?','No.','unknown'),
])
def test_contradictions_negated_questions_and_unrelated_context_stay_unknown(question,reply,value):
    source=turns(question,reply)
    assert validate_debt_branch_answers({'current_enrollment':answer(source,value)},source,30)['current_enrollment']['value']=='unknown'


def test_reviewed_payment_answer_does_not_require_an_irrelevant_alternative():
    source=turns('Are you making minimum payments or are you behind?', 'More than minimum.')
    result=validate_debt_branch_answers({'payment_status':answer(source)},source,30)['payment_status']
    assert result['value']=='current'


def test_index_and_literal_quote_must_both_match():
    source=turns();supplied=answer(source);supplied['evidence'][1]['excerpt']='Yes.'
    assert validate_debt_branch_answers({'current_enrollment':supplied},source,30)['current_enrollment']['value']=='unknown'
    supplied=answer(source);supplied['evidence'][1]['segment_index']=0
    assert validate_debt_branch_answers({'current_enrollment':supplied},source,30)['current_enrollment']['value']=='unknown'


def test_failed_branch_keeps_the_real_location_error_for_dependent_questions(monkeypatch):
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for,install_response,metadata
    response=response_for(PROFILE);body=json.loads(response.choices[0].message.content)
    body['branch_answers']['current_enrollment']={'value':'no','evidence':[{'excerpt':'fabricated quote that did not occur','segment_index':0}],'rationale':'claimed answer'}
    response.choices[0].message.content=json.dumps(body);install_response(monkeypatch,response)
    meta=metadata('DEBT');result=grade_program_call(meta['timestamp_segments'][0]['text'],meta)
    branch=result['branch_answers']['current_enrollment']
    assert branch['value']=='unknown' and branch['validation_code']=='excerpt_mismatch'
    dependent=next(c for c in result['criteria'] if c['criterion_id']=='DEBT_ENROLLED_PROVIDER')
    assert dependent['status']=='not_applicable'
    previous = dependent['question_credit_previous_decision']
    assert previous['branch_blockers']['current_enrollment']['validation_code']=='excerpt_mismatch'
    assert result['score'] is None


def test_rejected_criterion_quote_is_kept_only_as_unverified_audit_data():
    from evidence_timestamps import validate_criterion_evidence
    raw={'status':'pass','evidence':[{'excerpt':'invented speech','segment_index':0}]}
    result,error=validate_criterion_evidence(raw,turns(),30)
    assert error=='excerpt_mismatch' and result['status']=='review_required'
    assert result['evidence']==[] and result['evidence_verified'] is False
    assert result['unverified_evidence']==raw['evidence']


@pytest.mark.parametrize('role', ['agent', 'specialist', 'unknown', None])
def test_long_located_agent_or_unknown_quotes_cannot_authorize_branch_exclusions(role):
    source = [dict(text='I am not currently enrolled in a debt relief program',
                   start=1, end=5, speaker_role=role, speaker_id='voice',
                   recording_id='recording', ingestion_id=1)]
    supplied = dict(value='no', evidence=[dict(excerpt=source[0]['text'], segment_index=0)])
    result = validate_debt_branch_answers({'current_enrollment': supplied}, source, 10)['current_enrollment']
    assert result['value'] == 'unknown' and result['evidence'] == []
    assert result['validation_code'] == 'branch_reply_interpretation_unresolved'
    assert result['unverified_evidence'] == supplied['evidence']


def test_located_long_customer_branch_statement_remains_usable():
    source = [dict(text='I am not currently enrolled in a debt relief program',
                   start=1, end=5, speaker_role='customer', speaker_id='customer',
                   recording_id='recording', ingestion_id=1)]
    supplied = dict(value='no', evidence=[dict(excerpt=source[0]['text'], segment_index=0)])
    assert validate_debt_branch_answers({'current_enrollment': supplied}, source, 10)['current_enrollment']['value'] == 'no'


@pytest.mark.parametrize('text,value,expected', [
    ("You're currently making the minimum payments", 'current', 'unknown'),
    ('Are you current on your payments?', 'current', 'unknown'),
    ('I think I am current on my payments', 'current', 'unknown'),
    ('I am not current on my payments', 'current', 'unknown'),
    ('I am behind on my payments', 'current', 'unknown'),
    ('I am current on my payments', 'current', 'current'),
    ('I am making minimum payments', 'current', 'current'),
    ('I am behind on my payments', 'behind', 'behind'),
])
def test_payment_branch_needs_positive_customer_answer(text, value, expected):
    source = turns(reply=text)[1:]
    original = copy.deepcopy(source)
    supplied = dict(value=value, evidence=[dict(excerpt=text, segment_index=0)])
    result = validate_debt_branch_answers({'payment_status': supplied}, source, 30)['payment_status']
    assert result['value'] == expected
    assert source == original


def test_customer_question_and_staff_answer_do_not_prove_payment_branch():
    source = turns("You're currently making the minimum payments", 'About minimum or a little more.')
    source[0]['speaker_role'] = 'homeowner'
    source[1]['speaker_role'] = 'agent'
    supplied = answer(source, 'current')
    result = validate_debt_branch_answers({'payment_status': supplied}, source, 30)['payment_status']
    assert result['value'] == 'unknown'
    assert result['validation_code'] == 'branch_reply_interpretation_unresolved'
    assert result['unverified_evidence'] == supplied['evidence']


def test_conflicting_customer_payment_statements_cannot_authorize_exclusion():
    source = turns('I am current on my payments', 'I am behind on my payments')
    source[0]['speaker_role'] = 'homeowner'
    result = validate_debt_branch_answers({'payment_status': answer(source, 'current')}, source, 30)['payment_status']
    assert result['value'] == 'unknown'


def test_unproven_payment_branch_withholds_points_and_months_exclusion():
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for, metadata
    from program_calibration import score_program_decisions
    raw = json.loads(response_for(PROFILE).choices[0].message.content)
    meta = metadata('DEBT')
    meta['timestamp_segments'].append(dict(text="You're currently making the minimum payments",
        start=20, end=25, speaker_role='customer', speaker_id='customer', recording_id='fixture', ingestion_id=1))
    index = len(meta['timestamp_segments']) - 1
    raw['branch_answers']['payment_status'] = dict(value='current', evidence=[
        dict(excerpt="You're currently making the minimum payments", segment_index=index)])
    original = copy.deepcopy((raw, meta))
    result = score_program_decisions(meta['timestamp_segments'][0]['text'], meta, raw, program='DEBT')
    assert original == (raw, meta)
    assert result['branch_answers']['payment_status']['value'] == 'unknown'
    assert result['score'] is None
    for key in ('DEBT_PAYMENT_STATUS', 'DEBT_MONTHS_BEHIND'):
        item = next(c for c in result['criteria'] if c['criterion_id'] == key)
        assert item['status'] == 'review_required'
        assert item['points_earned'] is None
