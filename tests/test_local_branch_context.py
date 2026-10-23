from copy import deepcopy
from program_calibration import validate_debt_branch_answers
from transcript_hold_review import apply_candidates


def fixture():
    texts = [('Are you currently enrolled in a debt relief program?', 'agent', 'a'),
             ('No.', 'customer', 'c'), ('Are you making minimum payments?', 'agent', 'a'),
             ('Yes.', 'customer', 'c')]
    turns = [dict(text=t, speaker_role=r, speaker_id=v, ingestion_id=7, recording_id='r') for t,r,v in texts]
    supplied={field:{'value':value,'evidence':[{'segment_index':i,'excerpt':turns[i]['text']} for i in indices]}
              for field,value,indices in [('current_enrollment','no',[0,1]),('payment_status','current',[2,3])]}
    branches=validate_debt_branch_answers(supplied,turns,None)
    cid='DEBT_BRANCH_ACCURACY'
    grade={'program':'DEBT','criteria':[{'criterion_id':cid,'status':'review_required','points':1,'points_earned':None}]}
    proposed={'criterion_id':cid,'status':'pass','points_earned':1,
              'evidence':[{'segment_index':2,'excerpt':turns[2]['text']}],
              'rationale':'The non-enrolled current-payment script path was followed.'}
    return turns,branches,grade,proposed,{cid:{'supported':True}}


def test_separately_validated_customer_branch_context_is_explicitly_retained():
    turns,branches,grade,proposed,approved=fixture()
    original=deepcopy((grade,branches,turns,proposed))
    after,changes,blocked=apply_candidates(grade,[proposed],branches,turns,'',approved)
    assert len(changes)==1 and not blocked
    assert after['criteria'][0]['local_branch_context_included'] is True
    assert any(e.get('speaker_role')=='customer' for e in after['criteria'][0]['evidence'])
    assert original==(grade,branches,turns,proposed)


def test_missing_customer_branch_proof_is_still_a_hold():
    turns,branches,grade,proposed,approved=fixture()
    branches.pop('payment_status')
    _,changes,blocked=apply_candidates(grade,[proposed],branches,turns,'',approved)
    assert not changes and blocked['DEBT_BRANCH_ACCURACY']=='script_path_customer_answers_unresolved'


def test_source_role_change_is_not_overridden_by_a_cached_verified_label():
    turns,branches,grade,proposed,approved=fixture()
    turns[1]['speaker_role']='unknown'
    _,changes,_=apply_candidates(grade,[proposed],branches,turns,'',approved)
    assert not changes


def test_branch_context_cannot_turn_an_unverified_omission_into_a_failure():
    turns,branches,grade,proposed,approved=fixture()
    proposed.update(status='fail',points_earned=0,evidence=[],rationale='A required question was absent.')
    _,changes,blocked=apply_candidates(grade,[proposed],branches,turns,'',approved)
    assert not changes and blocked['DEBT_BRANCH_ACCURACY']=='unverified_omission'
