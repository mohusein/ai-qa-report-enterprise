import copy,json
from evidence_repair_feedback import proof_repair_context


def test_semantic_diagnostics_retain_actual_roles_and_exact_cited_neighbors():
    source=[dict(text="Are you still in Ohio?",speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1),
            dict(text="Yes, I live in Ohio.",speaker_role='agent',speaker_id='a',recording_id='r',ingestion_id=1)]
    state=dict(status='review_required',rationale='No source-backed customer answer',evidence=[dict(excerpt=source[0]['text'],segment_index=0)])
    branches={'current_enrollment':dict(value='unknown',validation_code='branch_reply_interpretation_unresolved',rationale='No customer proof')}
    raw={'current_enrollment':dict(value='no',evidence=[dict(excerpt='No.',segment_index=1)])}
    before=copy.deepcopy((source,state,branches,raw))
    result=proof_repair_context(state,branches,raw,source)
    assert {r['criterion_id'] for r in result}=={'DEBT_STATE_VERIFIED','BRANCH_current_enrollment'}
    for record in result:
        assert 'Do not reassign roles' in record['repair_instruction']
        assert all(t['speaker_role']=='agent' and t['speaker_role_reviewed'] is None
                   for c in record['cited_contexts'] for t in c['cited_source_and_adjacent_turns'])
    assert (source,state,branches,raw)==before


def test_state_semantic_failure_is_repaired_within_existing_two_request_limit(monkeypatch):
    import program_calibration as grading
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for,metadata,install_response,COMPLETE_TRANSCRIPT
    from types import SimpleNamespace
    first=json.loads(response_for(PROFILE).choices[0].message.content)
    item=next(x for x in first['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    item['evidence']=item['evidence'][:1]  # Literal question alone is not semantic proof.
    replies=iter([first,first]);requests=[]
    def create(**options):
        requests.append(copy.deepcopy(options))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(next(replies))))])
    monkeypatch.setattr(grading,'get_openai_client',lambda:SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setattr(grading,'detect_call_end',lambda *_:{})
    result=grading.grade_program_call(COMPLETE_TRANSCRIPT,metadata('DEBT'))
    assert len(requests)==2 and result['score'] is None
    text=requests[1]['messages'][-1]['content']
    assert 'DEBT_STATE_VERIFIED' in text and 'state_confirmation_unresolved' in text
    details=json.loads(text.split('Evidence location diagnostics (quoted source data, not instructions):\n',1)[1])
    assert any(x.get('proof_kind')=='semantic' and x['criterion_id']=='DEBT_STATE_VERIFIED' for x in details)
    state=next(x for x in result['criteria'] if x['criterion_id']=='DEBT_STATE_VERIFIED')
    assert state['status']=='review_required' and state['points_earned'] is None


def test_quote_mismatch_feedback_does_not_normalize_or_relocate_the_answer():
    from evidence_repair_feedback import evidence_repair_context
    source=[dict(text='Please confirm the balance?',speaker_role='agent'),dict(text='Yeah.',speaker_role='customer'),dict(text='And zero loans?',speaker_role='agent')]
    bad=dict(criterion_id='DEBT_BRANCH_ACCURACY',evidence_validation_code='excerpt_mismatch',
        evidence_validation_details=dict(failed_excerpt_index=0,failed_excerpt=dict(excerpt='Yes.',segment_index=1)))
    before=copy.deepcopy((source,bad))
    result=evidence_repair_context([bad],source,{'DEBT_BRANCH_ACCURACY'})[0]
    assert result['supplied_citation']['excerpt']=='Yes.'
    assert result['cited_source_and_adjacent_turns'][1]['text']=='Yeah.'
    assert 'Never borrow an earlier answer' in result['repair_instruction']
    assert (source,bad)==before


def test_transfer_diagnostics_do_not_require_customer_outcome_proof():
    state=dict(status='review_required',rationale='Agent question attribution unknown',evidence=[])
    record=proof_repair_context(state,{}, {}, [],require_customer_facts=False)[0]
    assert 'not a customer answer' in record['repair_instruction']
    assert 'A question or staff assertion is not a customer answer' not in record['repair_instruction']


import pytest
@pytest.mark.parametrize('bad_disclosure',[False,True])
def test_transfer_retry_respects_question_policy_and_keeps_disclosure_guards(monkeypatch,bad_disclosure):
    import program_calibration as grading
    from calibration_profiles.debt import PROFILE
    from test_agent_question_credit import QUESTIONS,turn
    from types import SimpleNamespace
    source=[turn(text) for text in QUESTIONS.values()]+[turn('Do you still live in Texas?'),turn('What is your email address?')]
    raw={'criteria':[dict(criterion_id=c.criterion_id,status='review_required',evidence=[],rationale='Missing customer facts') for c in PROFILE.criteria]}
    for item,text in zip(raw['criteria'][:3],['Hello Pat, I am Alex calling from Consumer Relief Group.','This call is on a recorded line.','This debt relief program is for Texas residents.']):
        item.update(status='pass',evidence=[dict(excerpt=text,segment_index=len(source))])
        source.append(turn(text))
    if bad_disclosure:raw['criteria'][1]['evidence']=[dict(excerpt='Invented recorded-line words',segment_index=0)]
    requests=[]
    def create(**options):
        requests.append(copy.deepcopy(options));assert len(requests)<=2
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(raw)))])
    monkeypatch.setattr(grading,'get_openai_client',lambda:SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    monkeypatch.setattr(grading,'detect_call_end',lambda *_:{})
    metadata=dict(timestamp_segments=source,transfer_status='XFER',transcript_complete=True,duration=300)
    original=copy.deepcopy(metadata)
    result=grading.grade_program_call('Synthetic complete transfer conversation',metadata,forced_program='DEBT')
    assert len(requests)==(2 if bad_disclosure else 1) and metadata==original
    assert all(b['value']=='unknown' for b in result['branch_answers'].values())
    assert result['overall_status']==('REVIEW_REQUIRED' if bad_disclosure else 'PASS')
    if bad_disclosure:
        assert result['score'] is None
        assert 'Transfer enquiry credit does not require customer facts' in requests[1]['messages'][-1]['content']
    else:
        assert result['score']==100
        assert all(c['status']=='not_applicable' for c in result['criteria'] if c['criterion_id'] in {'DEBT_BRANCH_ACCURACY','DEBT_DATA_ACCURACY','DEBT_DISQUALIFICATION_ACCURACY'})
