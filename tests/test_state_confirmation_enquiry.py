import copy
import pytest
from debt_question_credit import find_agent_question
from transfer_question_policy import resolve


@pytest.mark.parametrize('text',[
    "You're still living in New York, correct?",
    "Helping residents with a program. You're still living in New York, correct?",
    'You are currently residing in Ohio, right?',
    'You still live in Connecticut?',
])
@pytest.mark.parametrize('timed',[True,False])
def test_actual_state_enquiry_gets_question_credit_without_claiming_customer_residence(text,timed):
    turn=dict(text=text,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)
    if timed:turn.update(start=1,end=5)
    source=[turn];original=copy.deepcopy(source)
    proof=find_agent_question('DEBT_STATE_VERIFIED',source,20)
    assert proof and proof['evidence_verified'] is True
    result=resolve(dict(criterion_id='DEBT_STATE_VERIFIED',status='review_required'),source,20)
    assert result['status']=='pass' and result['question_credit_policy']=='transfer-agent-questions-v1'
    assert source==original and all('speaker_role_reviewed' not in q for q in source)
    if not timed:assert all('start_seconds' not in q for q in proof['evidence'])


@pytest.mark.parametrize('text',[
    "You're still living in New York.",
    "She's a New York resident.",
    "We should ask you're still living in New York, correct?",
    'I never ask you still live in Ohio?',
])
def test_statements_handoffs_and_hypotheticals_never_count_as_enquiries(text):
    turn=dict(text=text,start=1,end=4,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)
    assert find_agent_question('DEBT_STATE_VERIFIED',[turn],20) is None


@pytest.mark.parametrize('change',[{'speaker_role':'customer'},{'speaker_role':'unknown'},
    {'speaker_id':None},{'grading_authorized':False},{'speaker_role_reviewed':False}])
def test_state_question_credit_requires_source_backed_authorized_agent(change):
    turn=dict(text="You're still living in New York, correct?",start=1,end=4,speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)
    turn.update(change)
    assert find_agent_question('DEBT_STATE_VERIFIED',[turn],20) is None
