import copy
import pytest
from evidence_timestamps import validate_criterion_evidence
from grading_contract import response_format
from calibration_profiles.debt import PROFILE


def segments():
    return [dict(text='This is an exact recorded line disclosure.',start=1,end=4,speaker='Agent',speaker_id='a',speaker_role='agent',ingestion_id=7,recording_id='r'),
            dict(text='No.',start=5,end=6,speaker='Customer',speaker_id='c',speaker_role='homeowner',ingestion_id=7,recording_id='r')]


def test_supplied_standalone_turn_index_locates_long_quote_without_assigning_roles():
    source=segments(); before=copy.deepcopy(source)
    item={'status':'pass','evidence':[dict(excerpt=source[0]['text'],turn_index=0,segment_index=None,question_turn_index=None,question_excerpt=None)]}
    result,error=validate_criterion_evidence(item,source,10)
    assert error is None and result['evidence_verified']
    assert result['evidence'][0]['start_seconds']==1
    assert result['evidence'][0]['segment_index']==0
    assert 'speaker_role_reviewed' not in result['evidence'][0]
    assert source==before and item['evidence'][0]['segment_index'] is None
    assert validate_criterion_evidence(result,source,10)[1] is None


@pytest.mark.parametrize('changes',[{'turn_index':True},{'turn_index':-1},{'turn_index':2},{'turn_index':'0'}, {'excerpt':'Words that never occurred'}, {'segment_index':0}, {'question_turn_index':0}, {'question_excerpt':'Invented context?'}])
def test_invalid_or_mixed_references_do_not_fall_back(changes):
    quote=dict(excerpt=segments()[0]['text'],turn_index=0)
    quote.update(changes)
    result,error=validate_criterion_evidence({'status':'pass','evidence':[quote]},segments(),10)
    assert error and result['status']=='review_required' and not result['evidence_verified']


def test_standalone_index_cannot_promote_short_unreviewed_reply():
    result,error=validate_criterion_evidence({'status':'pass','evidence':[{'excerpt':'No.','turn_index':1}]},segments(),10)
    assert error is None and result['status']=='review_required'
    assert result['evidence_location_status']=='located'


def test_disjoint_provider_shapes_prevent_mixed_anchors():
    import jsonschema
    schema=response_format(PROFILE)['json_schema']['schema']['properties']['criteria']['items']['anyOf'][0]['properties']['evidence']['items']
    jsonschema.validate({'excerpt':'Exact words','segment_index':0},schema)
    jsonschema.validate({'excerpt':'No.','turn_index':1,'question_turn_index':0,'question_excerpt':'Are you currently enrolled?'},schema)
    for invalid in [{'excerpt':'No.','turn_index':1}, {'excerpt':'No.','segment_index':1,'turn_index':1,'question_turn_index':0,'question_excerpt':'Are you enrolled?'}, {'excerpt':'No.','segment_index':None,'turn_index':1,'question_turn_index':0,'question_excerpt':'Are you enrolled?'}]:
        with pytest.raises(jsonschema.ValidationError):jsonschema.validate(invalid,schema)
