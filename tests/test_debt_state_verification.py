import copy
import pytest
from evidence_timestamps import validate_criterion_evidence
from debt_decision_validation import validate_debt_decision


def example(reply='Yes.', status='pass', handoff=False, cite_reply=True):
    source = [dict(text="You're still living in New York, correct?", start=1, end=4,
                   speaker_role='agent', speaker_id='a', ingestion_id=7, recording_id='r'),
              dict(text=reply, start=5, end=8, speaker_role='customer', speaker_id='c', ingestion_id=7, recording_id='r')]
    evidence = [{'excerpt': source[0]['text'], 'segment_index': 0}]
    if cite_reply:
        evidence.append({'excerpt': reply, 'segment_index': 1})
    if handoff:
        source.append(dict(text="She's a New York resident.", start=20, end=23,
                           speaker_role='customer', speaker_id='c', ingestion_id=7, recording_id='r'))
        evidence.append({'excerpt': source[2]['text'], 'segment_index': 2})
    item, error = validate_criterion_evidence(dict(criterion_id='DEBT_STATE_VERIFIED',
        status=status, points_earned=5 if status=='pass' else 0, evidence=evidence, rationale='Model interpretation'), source, 30)
    assert error is None
    return item, {'timestamp_segments': source}


@pytest.mark.parametrize('status', ['pass','fail'])
@pytest.mark.parametrize('reply', ["No, thank you. I'm not interested.", 'No.', 'Maybe.',
                                 'Yes, but I moved.', "She's a New York resident.", 'I live in Texas.'])
def test_unresolved_reply_never_becomes_a_state_pass_or_fail(status, reply):
    item, metadata = example(reply, status, handoff=True)
    original = copy.deepcopy((item, metadata))
    result = validate_debt_decision(item, [], {}, metadata, 30)
    assert result['status']=='review_required' and result['points_earned'] is None
    assert result['rule_validation']['code']=='state_confirmation_unresolved'
    assert result['model_decision']['status']==status
    assert (item, metadata)==original


@pytest.mark.parametrize('status', ['pass','fail'])
def test_question_and_customer_labeled_third_person_handoff_are_not_confirmation(status):
    item, metadata = example(status=status, handoff=True, cite_reply=False)
    assert validate_debt_decision(item, [], {}, metadata, 30)['status']=='review_required'


@pytest.mark.parametrize('reply', ['Yes.', 'Correct.', 'I am.', 'I still live in New York.'])
@pytest.mark.parametrize('timed', [True,False])
def test_clear_cited_customer_confirmation_remains_valid_without_inventing_review_flags(reply,timed):
    item, metadata = example(reply)
    if not timed:
        for turn in metadata['timestamp_segments']:
            turn.pop('start');turn.pop('end')
        item, error = validate_criterion_evidence(item, metadata['timestamp_segments'], 30)
        assert error is None and item['timestamp_verified'] is False
    original = copy.deepcopy(metadata)
    result = validate_debt_decision(item, [], {}, metadata, 30)
    assert result['status']=='pass'
    assert result is item and result['points_earned']==5
    assert metadata==original and all('speaker_role_reviewed' not in t for t in metadata['timestamp_segments'])
    if not timed:
        assert all('start_seconds' not in q for q in result['evidence'])


@pytest.mark.parametrize('change', ['same_voice','wrong_role','cross_source','late','uncited_reply'])
def test_state_confirmation_preserves_identity_provenance_and_adjacency_guards(change):
    item, metadata = example()
    source=metadata['timestamp_segments']
    if change=='same_voice':source[1]['speaker_id']='a'
    elif change=='wrong_role':source[1]['speaker_role']='agent'
    elif change=='cross_source':source[1]['recording_id']='other'
    elif change=='late':source[1].update(start=25,end=27)
    else:item['evidence']=item['evidence'][:1]
    result=validate_debt_decision(item, [], {}, metadata, 30)
    assert result['status']=='review_required' and result['points_earned'] is None


def test_supported_confirmation_cannot_sustain_an_inconsistent_adverse_decision():
    item, metadata=example(status='fail')
    result=validate_debt_decision(item, [], {}, metadata, 30)
    assert result['status']=='review_required' and result['points_earned'] is None
    assert result['rule_validation']['code']=='state_decision_conflict'


def test_supported_state_keeps_fractional_points_and_pass_label(monkeypatch):
    import json
    import program_calibration as grading
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for, metadata, install_response, COMPLETE_TRANSCRIPT
    response=response_for(PROFILE)
    raw=json.loads(response.choices[0].message.content)
    state=next(x for x in raw['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    state['points_earned']=1
    response.choices[0].message.content=json.dumps(raw)
    install_response(monkeypatch,response)
    result=grading.grade_program_call(COMPLETE_TRANSCRIPT,metadata('DEBT'))
    item=next(x for x in result['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    assert item['status']=='pass' and item['points_earned']==1 and item['points']==5


@pytest.mark.parametrize('decision', ['pass','fail'])
def test_scoring_rejects_both_unsupported_state_interpretations(monkeypatch,decision):
    import json
    import program_calibration as grading
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for, metadata, install_response, COMPLETE_TRANSCRIPT
    response=response_for(PROFILE)
    raw=json.loads(response.choices[0].message.content)
    context=metadata('DEBT')
    context['timestamp_segments'][3]['text']="No, thank you. I'm not interested."
    context['timestamp_segments'].append(dict(text="She's a New York resident.",start=35,end=37,
        speaker_role='customer',speaker_id='customer',recording_id='fixture',ingestion_id=1))
    item=next(x for x in raw['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    item.update(status=decision,points_earned=5 if decision=='pass' else 0,
        evidence=[dict(excerpt="You're still living in New York, correct?",segment_index=2),
                  dict(excerpt="She's a New York resident.",segment_index=4)])
    response.choices[0].message.content=json.dumps(raw)
    install_response(monkeypatch,response)
    original=copy.deepcopy(context)
    result=grading.grade_program_call(COMPLETE_TRANSCRIPT,context)
    state=next(x for x in result['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    assert state['status']=='review_required' and state['points_earned'] is None
    assert state['model_decision']['status']==decision
    assert result['score'] is None and context==original


def test_reviewed_reply_index_cannot_be_borrowed_from_a_different_turn():
    item, metadata=example()
    reply=item['evidence'][1]
    reply.pop('segment_index')
    reply['turn_index']=7
    result=validate_debt_decision(item, [], {}, metadata, 30)
    assert result['status']=='review_required' and result['points_earned'] is None
