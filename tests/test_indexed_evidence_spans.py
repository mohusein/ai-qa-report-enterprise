import copy
import pytest
from evidence_timestamps import locate_segment_excerpt, locate_source_reply, validate_criterion_evidence
from program_calibration import validate_debt_branch_answers


def turns():
    return [
        dict(text="Are you currently enrolled", start=1, end=3, speaker="Agent", speaker_id="a", speaker_role="agent", ingestion_id=7, recording_id="r"),
        dict(text="in any debt relief program?", start=3, end=5, speaker="Agent", speaker_id="a", speaker_role="agent", ingestion_id=7, recording_id="r"),
        dict(text="Yes.", start=6, end=7, speaker="Customer", speaker_id="c", speaker_role="homeowner", ingestion_id=7, recording_id="r"),
    ]


def question():
    return dict(excerpt="Are you currently enrolled in any debt relief program?", segment_index=0)


def test_literal_indexed_span_preserves_source_identity_without_review_flags():
    source=turns(); original=copy.deepcopy(source)
    result=locate_segment_excerpt(question(),source,10)
    assert len(result)==1
    assert result[0]['segment_index']==0 and result[0]['end_segment_index']==1
    assert result[0]['start_seconds']==1 and result[0]['end_seconds']==5
    assert result[0]['speaker_id']=='a' and result[0]['speaker_role']=='agent'
    assert 'speaker_role_reviewed' not in result[0] and source==original


def test_customer_reply_uses_end_of_spanning_question_for_adjacency():
    item=dict(status='pass', evidence=[question(),dict(excerpt='Yes.',segment_index=2)])
    result,error=validate_criterion_evidence(item,turns(),10)
    assert error is None and result['evidence_verified'] is True
    reply=result['evidence'][1]
    assert reply['speaker_role']=='homeowner' and reply['start_seconds']==6
    assert reply['question_context']['end_seconds']==5
    answer=validate_debt_branch_answers({'current_enrollment':dict(value='yes',evidence=item['evidence'])},turns(),10)
    assert answer['current_enrollment']['value']=='yes'


@pytest.mark.parametrize('change',[
    {'speaker_id':'other'}, {'speaker_role':'homeowner'}, {'speaker':'Other voice'},
    {'ingestion_id':8}, {'recording_id':'other'}, {'start':20.01,'end':22},
    {'start':2,'end':5}, {'start':3,'end':3}, {'start':True}, {'end':50},
    {'text':'in another unrelated program?'},
])
def test_spans_cannot_cross_speakers_sources_bad_times_or_changed_words(change):
    source=turns();source[1].update(change)
    assert locate_segment_excerpt(question(),source,30)==[]


@pytest.mark.parametrize('change',[
    {'segment_index':True}, {'segment_index':-1}, {'segment_index':1},
    {'excerpt':'in any debt relief program?'},
    {'excerpt':'Are you currently enrolled in a debt relief program?'},
])
def test_wrong_anchor_or_nonliteral_quote_never_searches_neighboring_turns(change):
    assert locate_segment_excerpt({**question(),**change},turns(),10)==[]


def test_caller_cannot_forge_the_end_of_a_validated_span():
    result=locate_segment_excerpt({**question(),'end_segment_index':99},turns(),10)
    assert result[0]['end_segment_index']==1


@pytest.mark.parametrize('change',[{'speaker_role':'agent'},{'speaker_id':'a'},{'recording_id':'other'},{'start':21,'end':22}])
def test_spanning_question_does_not_bypass_customer_reply_checks(change):
    source=turns();source[2].update(change)
    assert locate_source_reply(dict(excerpt='Yes.',segment_index=2),question(),source,30)==[]


def test_single_anchored_turn_behavior_is_unchanged():
    quote=dict(excerpt='Are you currently enrolled',segment_index=0)
    assert 'end_segment_index' not in locate_segment_excerpt(quote,turns(),10)[0]


@pytest.mark.parametrize('field',['speaker_id','ingestion_id','recording_id'])
def test_spanning_requires_real_voice_and_recording_identity(field):
    source=turns()
    if field=='speaker_id':
        source[0][field]=source[1][field]=None
    else:
        for turn in source[:2]:
            turn['ingestion_id']=turn['recording_id']=None
    assert locate_segment_excerpt(question(),source,10)==[]


def test_quote_cannot_cross_more_than_eight_source_turns():
    source=[]
    for i in range(9):
        source.append({**turns()[0], 'text':f'word{i}', 'start':i, 'end':i+1})
    quote=' '.join(s['text'] for s in source)
    assert locate_segment_excerpt(dict(excerpt=quote,segment_index=0),source,20)==[]


def test_quote_cannot_bridge_an_invalid_intervening_turn():
    source=turns()
    source.insert(1,{**source[0],'text':'intervening words','start':2,'end':2})
    assert locate_segment_excerpt(question(),source,10)==[]
