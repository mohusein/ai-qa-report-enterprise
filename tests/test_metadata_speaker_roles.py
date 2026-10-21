import copy
import pytest
from speaker_roles import recover_source_named_roles


def fixture(opening="So, hi there, my name is Jordan. I'm calling from Consumer Relief Group on a recorded line."):
    return {'timestamps':[
        {'start':0,'end':5,'speaker_id':'s0','speaker':'s0','speaker_role':'unknown','text':opening},
        {'start':6,'end':7,'speaker_id':'s1','speaker':'s1','speaker_role':'unknown','text':'Hello.'}],
        'speaker_attribution':{'status':'partial'}}, {'agent_name':'Example, Jordan','agent_correlation_status':'RESOLVED','agent_username':'synthetic'}


def test_source_matched_greeting_recovers_agent_without_mutation():
    data,metadata=fixture();before=copy.deepcopy(data);out=recover_source_named_roles(data,metadata)
    assert out['timestamps'][0]['speaker_role']=='agent'
    assert out['timestamps'][0]['speaker_id']=='s0'
    assert data==before


@pytest.mark.parametrize('opening',[
    "So, hi there, you said my name is Jordan.",
    "So, hi there, she told me my name is Jordan.",
    "The agent said my name is Jordan.",
    "So, hi there, my name is Alex.",
])
def test_reported_or_wrong_identity_does_not_recover_roles(opening):
    data,metadata=fixture(opening);assert recover_source_named_roles(data,metadata) is data


@pytest.mark.parametrize('guard',['reviewed','collision','supplied_role'])
def test_existing_review_roles_and_collision_guards_preserved(guard):
    data,metadata=fixture()
    if guard=='reviewed':data['speaker_attribution']['status']='verified'
    elif guard=='collision':data['speaker_attribution']['identity_collisions']=[{'speaker_id':'s0'}]
    else:data['timestamps'][0]['speaker_role']='banker'
    assert recover_source_named_roles(data,metadata) is data


def test_third_voice_without_staff_identity_is_not_assumed_customer():
    data,metadata=fixture();data['timestamps'].append({'start':10,'end':11,'speaker_id':'s2','speaker':'s2','speaker_role':'unknown','text':'Hello'})
    out=recover_source_named_roles(data,metadata)
    assert [r['speaker_role'] for r in out['timestamps']]==['agent','unknown','unknown']



def test_partial_human_review_and_unresolved_source_account_are_not_overwritten():
    data,metadata=fixture();data['speaker_attribution']['review_status']='reviewed'
    assert recover_source_named_roles(data,metadata) is data
    data,metadata=fixture();metadata['agent_correlation_status']='PENDING'
    assert recover_source_named_roles(data,metadata) is data
