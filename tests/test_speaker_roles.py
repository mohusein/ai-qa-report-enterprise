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
