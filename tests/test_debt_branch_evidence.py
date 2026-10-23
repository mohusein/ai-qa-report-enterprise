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
    assert dependent['status']=='review_required'
    assert dependent['branch_blockers']['current_enrollment']['validation_code']=='excerpt_mismatch'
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


@pytest.mark.parametrize('field,question,reply,declared,expected', [
    ('current_enrollment', 'Are you currently enrolled in a debt relief program?', 'No.', 'no', 'no'),
    ('current_enrollment', 'Are you currently enrolled in a debt relief program?', 'No.', 'yes', 'unknown'),
    ('current_enrollment', 'Are you currently enrolled in a debt relief program?', 'Yes.', 'no', 'unknown'),
    ('current_enrollment', 'Are you not enrolled in a debt relief program?', 'No.', 'no', 'unknown'),
    ('current_enrollment', 'Are you currently enrolled in a debt relief program?', 'No, but I applied.', 'no', 'unknown'),
    ('comparison_interest', 'Would you be interested in comparing providers?', 'Yes.', 'no', 'unknown'),
    ('payment_status', 'Are you making minimum payments or are you behind?', 'More than minimum.', 'behind', 'unknown'),
])
@pytest.mark.parametrize('timed', [True, False])
def test_reviewed_reply_location_never_proves_a_contradictory_branch(field, question, reply, declared, expected, timed):
    source = turns(question, reply)
    if not timed:
        for turn in source:
            turn.pop('start')
            turn.pop('end')
    supplied = dict(value=declared, evidence=[dict(excerpt=reply, turn_index=1,
        question_turn_index=0, question_excerpt=question)])
    before = copy.deepcopy((source, supplied))
    result = validate_debt_branch_answers({field: supplied}, source, 30)[field]
    assert result['value'] == expected
    assert (source, supplied) == before
    if expected == 'unknown':
        assert result['evidence'] == []
        assert result['validation_code'] == 'branch_reply_interpretation_unresolved'
        assert result['unverified_evidence'] == supplied['evidence']


@pytest.mark.parametrize('field,statement,declared,expected', [
    ('current_enrollment', 'I am not currently enrolled in a debt relief program.', 'no', 'no'),
    ('current_enrollment', 'I am not currently enrolled in a debt relief program.', 'yes', 'unknown'),
    ('current_enrollment', 'I am currently enrolled in a debt relief program.', 'yes', 'yes'),
    ('current_enrollment', 'I am currently enrolled in a debt relief program.', 'no', 'unknown'),
    ('current_enrollment', 'I\u2019m currently not enrolled in any debt settlement program.', 'no', 'no'),
    ('current_enrollment', 'I am not enrolled in a debt relief program but I applied yesterday.', 'no', 'unknown'),
    ('current_enrollment', 'I think I am enrolled in a debt relief program.', 'yes', 'unknown'),
    ('current_enrollment', 'I have twelve thousand dollars in credit card debt.', 'no', 'unknown'),
    ('comparison_interest', 'I am interested in comparing providers.', 'yes', 'yes'),
    ('comparison_interest', 'I am interested in comparing providers.', 'no', 'unknown'),
    ('comparison_interest', "I'm not interested in comparing providers.", 'no', 'no'),
    ('comparison_interest', "I'm not interested in comparing providers.", 'yes', 'unknown'),
    ('payment_status', 'I am current on my payments.', 'current', 'current'),
    ('payment_status', 'I am current on my payments.', 'behind', 'unknown'),
    ('payment_status', 'I am behind on my payments.', 'behind', 'behind'),
    ('payment_status', 'I am behind on my payments.', 'current', 'unknown'),
    ('payment_status', 'I am paying more than the minimum payments.', 'current', 'current'),
    ('payment_status', 'I am current on my mortgage payments.', 'current', 'unknown'),
])
def test_long_customer_branch_evidence_requires_an_explicit_supported_statement(field, statement, declared, expected):
    source = [dict(text=statement, start=1, end=5, speaker_role='customer', speaker_id='c',
                   recording_id='r', ingestion_id=7)]
    supplied = dict(value=declared, evidence=[dict(excerpt=statement, segment_index=0)])
    result = validate_debt_branch_answers({field: supplied}, source, 30)[field]
    assert result['value'] == expected
    if expected == 'unknown':
        assert result['evidence'] == [] and result['unverified_evidence'] == supplied['evidence']


@pytest.mark.parametrize('second', ['I have a steady income.', 'I am currently enrolled in a debt relief program.'])
def test_unrelated_customer_text_cannot_authorize_agent_branch_or_resolve_contradictions(second):
    source = [dict(text='I am not currently enrolled in a debt relief program.', start=1, end=4,
                   speaker_role='agent' if second == 'I have a steady income.' else 'customer',
                   speaker_id='a', recording_id='r', ingestion_id=7),
              dict(text=second, start=5, end=8, speaker_role='customer', speaker_id='c',
                   recording_id='r', ingestion_id=7)]
    supplied = dict(value='no', evidence=[dict(excerpt=turn['text'], segment_index=i)
                                        for i, turn in enumerate(source)])
    result = validate_debt_branch_answers({'current_enrollment': supplied}, source, 30)['current_enrollment']
    assert result['value'] == 'unknown' and result['evidence'] == []


@pytest.mark.parametrize('indexed', [True, False])
@pytest.mark.parametrize('suffix', [', but I applied yesterday.', ' except I enrolled last week.', ' and I am not sure.'])
def test_explicit_statement_fragment_cannot_remove_customer_qualification(indexed, suffix):
    excerpt = 'I am not currently enrolled in a debt relief program'
    source = [dict(text=excerpt + suffix, start=1, end=5, speaker_role='customer', speaker_id='c',
                   recording_id='r', ingestion_id=7)]
    quote = dict(excerpt=excerpt)
    if indexed:
        quote['segment_index'] = 0
    supplied = dict(value='no', evidence=[quote])
    result = validate_debt_branch_answers({'current_enrollment': supplied}, source, 30)['current_enrollment']
    assert result['value'] == 'unknown' and result['evidence'] == []
