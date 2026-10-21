import pytest

from speaker_roles import bind_customer_identity


def fixture():
    return {'timestamps': [
        {'start': 1, 'end': 2, 'text': 'Is this Daniel?', 'speaker_id': 'SPEAKER_09', 'speaker_role': 'agent'},
        {'start': 3, 'end': 4, 'text': "Yeah, who's talking?", 'speaker_id': 'SPEAKER_04', 'speaker_role': 'unknown'},
        {'start': 5, 'end': 6, 'text': 'Hello.', 'speaker_id': 'SPEAKER_02', 'speaker_role': 'unknown'},
    ], 'speaker_attribution': {'roles': {'SPEAKER_09': 'agent'}}}


def test_source_named_customer_is_bound_even_with_third_voice():
    result = bind_customer_identity(fixture(), {'lead_first_name': 'DANIEL'})
    assert [t['speaker_role'] for t in result['timestamps']] == ['agent', 'homeowner', 'unknown']
    assert result['speaker_attribution']['customer_identity_anchors']


def test_mismatched_source_name_does_not_guess_customer():
    assert bind_customer_identity(fixture(), {'lead_first_name': 'Andrew'})['timestamps'][1]['speaker_role'] == 'unknown'


def test_unconfirmed_response_does_not_establish_identity():
    data = fixture()
    data['timestamps'][1]['text'] = 'Wrong number.'
    assert bind_customer_identity(data, {'lead_first_name': 'Daniel'})['timestamps'][1]['speaker_role'] == 'unknown'


def test_staff_cluster_is_not_relabelled_as_customer():
    data = fixture()
    data['timestamps'][1]['speaker_role'] = 'banker'
    assert bind_customer_identity(data, {'lead_first_name': 'Daniel'})['timestamps'][1]['speaker_role'] == 'banker'


@pytest.mark.parametrize('answer',[
    'This is his brother.', 'This is not Daniel.', 'Yes, I can get him.',
    'Yeah, wrong number.', 'Yes, this is Andrew.', 'Speaking to his wife.',
])
def test_ambiguous_or_contradictory_answer_cannot_bind_customer(answer):
    data=fixture();data['timestamps'][1]['text']=answer
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'}) is data


@pytest.mark.parametrize('answer',['Yes.','Yeah, who\'s talking?','Speaking.','This is Daniel.','Yes, this is Daniel.'])
def test_explicit_identity_answers_still_bind_customer(answer):
    data=fixture();data['timestamps'][1]['text']=answer
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'})['timestamps'][1]['speaker_role']=='homeowner'


def test_permission_to_get_customer_is_not_identity_confirmation():
    data=fixture();data['timestamps'][0]['text']='May I speak with Daniel?';data['timestamps'][1]['text']='Yes.'
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'}) is data


@pytest.mark.parametrize('agent_key,answer_key', [('speaker','speaker_id'), ('speaker_id','speaker'), ('speaker','speaker')])
def test_mixed_identity_fields_cannot_bind_same_acoustic_voice(agent_key, answer_key):
    data=fixture()
    data['timestamps'][0].pop('speaker_id');data['timestamps'][0][agent_key]='SPEAKER_09'
    data['timestamps'][1].pop('speaker_id');data['timestamps'][1][answer_key]='SPEAKER_09'
    assert bind_customer_identity(data, {'lead_first_name':'Daniel'}) is data


def test_fallback_identity_preserves_staff_exclusion_on_other_turns():
    data=fixture();data['timestamps'][2].pop('speaker_id')
    data['timestamps'][2].update(speaker='SPEAKER_04',speaker_role='banker')
    assert bind_customer_identity(data, {'lead_first_name':'Daniel'}) is data


def test_distinct_fallback_customer_identity_propagates_without_mutating_input():
    import copy
    data=fixture();data['timestamps'][1]['speaker']=data['timestamps'][1].pop('speaker_id')
    data['timestamps'].append({'start':7,'end':8,'text':'Hello again.','speaker':'SPEAKER_04','speaker_role':'unknown'})
    before=copy.deepcopy(data);result=bind_customer_identity(data, {'lead_first_name':'Daniel'})
    assert result['timestamps'][1]['speaker_role']=='homeowner'
    assert result['timestamps'][3]['speaker_role']=='homeowner'
    assert result['timestamps'][1]['speaker_id']==result['timestamps'][3]['speaker_id']=='SPEAKER_04'
    assert result['timestamps'][0]['speaker_role']=='agent'
    assert result['timestamps'][2]['speaker_role']=='unknown'
    assert data==before


@pytest.mark.parametrize('value', [None, 3, ' UNKNOWN ', 'UNRESOLVED'])
def test_invalid_agent_identity_cannot_anchor_customer(value):
    data=fixture();data['timestamps'][0]['speaker_id']=value
    assert bind_customer_identity(data, {'lead_first_name':'Daniel'}) is data


@pytest.mark.parametrize('placeholder', ['Unknown speaker','speaker_unknown','None','null',' UNRESOLVED ',' unknown '])
@pytest.mark.parametrize('field', ['speaker_id','speaker'])
def test_placeholder_customer_identity_never_creates_role_or_audit_anchor(placeholder,field):
    import copy
    data=fixture();data['timestamps'][1].pop('speaker_id')
    data['timestamps'][1][field]=placeholder
    before=copy.deepcopy(data)
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'}) is data
    assert data==before
    assert 'customer_identity_anchors' not in data['speaker_attribution']


@pytest.mark.parametrize('placeholder', ['Unknown speaker','speaker_unknown','None','null'])
def test_placeholder_agent_identity_cannot_establish_a_customer(placeholder):
    data=fixture();data['timestamps'][0]['speaker_id']=placeholder
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'}) is data
@pytest.mark.parametrize('question', [
    'Is this Daniel or his brother?',
    'Did someone ask you is this Daniel?',
    'Is this Daniel? Can you hear me?',
    'Is this Daniel? Are you available?',
    'If I ask is this Daniel, will you say yes?',
])
@pytest.mark.parametrize('answer', ['Yes.', 'Speaking.'])
def test_compound_or_reported_question_cannot_anchor_customer(question, answer):
    data=fixture();data['timestamps'][0]['text']=question;data['timestamps'][1]['text']=answer
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'}) is data


@pytest.mark.parametrize('question', ['Is this Daniel?', 'Hello, is this Daniel?', 'Am I speaking with Daniel?'])
def test_direct_single_person_question_still_supports_confirmation(question):
    data=fixture();data['timestamps'][0]['text']=question
    assert bind_customer_identity(data,{'lead_first_name':'Daniel'})['timestamps'][1]['speaker_role']=='homeowner'
