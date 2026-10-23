import copy
import pytest
from program_calibration import validate_debt_branch_answers


def check(question,reply='Yes.',change=None):
    source=[dict(text=question,start=1,end=5,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1),
            dict(text=reply,start=6,end=8,speaker_role='customer',speaker_id='c',recording_id='r',ingestion_id=1)]
    if change:source[1].update(change)
    original=copy.deepcopy(source)
    raw=dict(value='current',evidence=[dict(excerpt=s['text'],segment_index=i) for i,s in enumerate(source)])
    result=validate_debt_branch_answers({'payment_status':raw},source,30)['payment_status']
    assert source==original
    return result


@pytest.mark.parametrize('question',[
    'Okay, you making your current minimum payments on the $12,500 in the credit cards?',
    'You making your minimum payments?',
    'You currently paying the minimum payment?',
])
def test_clear_single_minimum_payment_question_accepts_exact_customer_yes(question):
    result=check(question)
    assert result['value']=='current' and result['validation_status']=='verified'
    assert result['evidence'][-1]['speaker_role']=='customer'
    assert result['evidence'][-1]['question_context']['speaker_role']=='agent'
    assert 'speaker_role_reviewed' not in result['evidence'][-1]


@pytest.mark.parametrize('question,reply',[
    ('You making minimum payments or are you behind?','Yes.'),
    ('Why you making minimum payments?','Yes.'),
    ('You making minimum payments but still behind?','Yes.'),
    ('You not making minimum payments?','Yes.'),
    ('You making minimum payments?','No.'),
    ('You making minimum payments?','Yes, except last month.'),
    ('You making minimum payments?','I think so.'),
])
def test_alternatives_negations_qualifiers_and_negative_answers_stay_unknown(question,reply):
    assert check(question,reply)['value']=='unknown'


@pytest.mark.parametrize('change',[{'speaker_role':'agent'},{'speaker_role':'unknown'},
    {'speaker_id':'a'},{'recording_id':'other'},{'ingestion_id':2}])
def test_payment_interpretation_never_waives_source_or_identity(change):
    assert check('You making your current minimum payments?',change=change)['value']=='unknown'


@pytest.mark.parametrize('criterion,text',[
    ('DEBT_CURRENT_ENROLLMENT',"You're working with any debt relief program at this time?"),
    ('DEBT_UNSECURED_LOAN_AMOUNT','You got any personal loans, payday loans, signature loans out there?'),
    ('DEBT_PAYMENT_STATUS','Okay, you making your current minimum payments on the $12,500 in the credit cards?'),
])
def test_colloquial_agent_enquiry_keeps_question_credit_separate_from_customer_facts(criterion,text):
    from debt_question_credit import find_agent_question
    source=[dict(text=text,start=1,end=4,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)]
    original=copy.deepcopy(source)
    proof=find_agent_question(criterion,source,10)
    assert proof and proof['evidence_verified'] is True
    assert source==original and proof['evidence'][0]['speaker_role']=='agent'
    assert find_agent_question(criterion,[{**source[0],'text':text[:-1]+'.'}],10) is None
    assert find_agent_question(criterion,[{**source[0],'speaker_role':'customer'}],10) is None


@pytest.mark.parametrize('text,accepted',[
    ("Alrighty ma'am, you said $12,500 just to verify correct in the credit card?",True),
    ('You said $12,500 in credit card debt, correct?',True),
    ('You said $12,500 in credit card limits, correct?',False),
    ('You said $12,500 in credit card rewards, correct?',False),
    ('You said $12,500 in credit card debt.',False),
    ('You should ask you said $12,500 in credit card debt correct?',False),
])
def test_balance_confirmation_is_only_agent_enquiry_credit(text,accepted):
    from debt_question_credit import find_agent_question
    source=dict(text=text,start=1,end=4,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)
    proof=find_agent_question('DEBT_CREDIT_CARD_AMOUNT',[source],10)
    assert bool(proof) is accepted
    if proof:assert proof['evidence'][0]['excerpt']==text
    assert find_agent_question('DEBT_CREDIT_CARD_AMOUNT',[{**source,'speaker_role':'customer'}],10) is None
