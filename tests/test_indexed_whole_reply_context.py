import copy
import pytest
from evidence_timestamps import validate_criterion_evidence


def source():
    return [dict(text='Do you have any unsecured loans?',start=1,end=4,speaker_role='agent',speaker_id='a',ingestion_id=1,recording_id='r'),
            dict(text='No.',start=5,end=6,speaker_role='customer',speaker_id='c',ingestion_id=1,recording_id='r')]


@pytest.mark.parametrize('anchor',['segment_index','turn_index'])
@pytest.mark.parametrize('timed',[True,False])
def test_explicit_whole_answer_keeps_its_actual_adjacent_question(anchor,timed):
    turns=source()
    if not timed:
        for t in turns:t.pop('start');t.pop('end')
    before=copy.deepcopy(turns)
    item,error=validate_criterion_evidence(dict(status='pass',evidence=[{'excerpt':'No.',anchor:1}]),turns,20)
    assert error is None and item['evidence_verified'] is True
    quote=item['evidence'][0]
    assert quote['segment_index']==1 and quote['speaker_role']=='customer'
    assert quote['question_context']['excerpt']==turns[0]['text']
    assert turns==before and 'speaker_role_reviewed' not in quote
    again,error=validate_criterion_evidence(item,turns,20)
    assert error is None and again['evidence']==item['evidence']
    if not timed:assert 'start_seconds' not in quote


@pytest.mark.parametrize('change', ['same_voice','agent_answer','unknown_answer','cross_source','not_question',
                                    'wrong_words','partial_answer','wrong_index','bare','mixed_anchors'])
def test_index_completion_cannot_waive_identity_or_literal_context_guards(change):
    turns=source();entry={'excerpt':'No.','segment_index':1}
    if change=='same_voice':turns[1]['speaker_id']='a'
    elif change=='agent_answer':turns[1]['speaker_role']='agent';turns[1]['speaker_id']=''
    elif change=='unknown_answer':turns[1]['speaker_role']='unknown'
    elif change=='cross_source':turns[1]['recording_id']='other'
    elif change=='not_question':turns[0]['text']='The customer has no unsecured loans.'
    elif change=='wrong_words':entry['excerpt']='Yes.'
    elif change=='partial_answer':turns[1]['text']='No, except for one personal loan.'
    elif change=='wrong_index':entry['segment_index']=0
    elif change=='bare':entry.pop('segment_index')
    else:entry['turn_index']=1
    result,error=validate_criterion_evidence(dict(status='pass',evidence=[entry]),turns,20)
    assert error and result['status']=='review_required'
