import copy
import pytest
from speaker_role_validation import evaluate, review_template


def fixture():
    candidate={'speaker_attribution':{'audio_sha256':'audio-a'},'timestamps':[
        {'start':0,'end':1,'text':'Hello','speaker_id':'s0','speaker_role':'agent'},
        {'start':1,'end':2,'text':'Yes','speaker_id':'s1','speaker_role':'homeowner'},
        {'start':2,'end':3,'text':'Specialist here','speaker_id':'s2','speaker_role':'banker'}]}
    reference=review_template(candidate,'audio-a')
    reference.update(review_status='reviewed',reviewed_by='Synthetic test reviewer',reviewed_at='2026-10-21T00:00:00Z')
    for row, role, person in zip(reference['utterances'],['agent','homeowner','banker'],['person-a','person-b','person-c']):
        row.update(expected_role=role,participant_id=person)
    return candidate,reference


def test_pending_template_never_claims_validation():
    c,r=fixture();template=review_template(c,'audio-a')
    assert not evaluate(c,template,'audio-a')['validated']
    assert all(not x['expected_role'] for x in template['utterances'])


def test_exact_review_passes_for_this_recording_only_without_mutation():
    c,r=fixture();before=copy.deepcopy((c,r));out=evaluate(c,r,'audio-a')
    assert out['validated'] and out['scope']=='this_recording_only'
    assert (c,r)==before


@pytest.mark.parametrize('change,error', [('audio','reference_audio_mismatch'),('text','reference_transcript_mismatch'),('coverage','complete_unique_utterance_review_required'),('reviewer','reviewer_and_review_time_required')])
def test_stale_or_incomplete_reference_fails_closed(change,error):
    c,r=fixture()
    if change=='audio':r['audio_sha256']='wrong'
    elif change=='text':c['timestamps'][0]['text']='Changed'
    elif change=='coverage':r['utterances'][1]['utterance_index']=0
    else:r['reviewed_by']=''
    out=evaluate(c,r,'audio-a');assert not out['validated'] and error in out['errors']


def test_role_swap_unknown_timing_and_merged_voices_each_block_validation():
    for change in ['role','unknown','timing','merged']:
        c,r=fixture()
        if change=='role':c['timestamps'][1]['speaker_role']='agent'
        elif change=='unknown':c['timestamps'][1]['speaker_id']='UNKNOWN'
        elif change=='timing':
            c['timestamps'][1]['end']=1
            from speaker_role_validation import transcript_digest
            r['transcript_sha256']=transcript_digest(c)
        else:c['timestamps'][2]['speaker_id']='s1'
        assert not evaluate(c,r,'audio-a')['validated'],change


def test_model_labels_do_not_fill_missing_human_roles():
    c,r=fixture();r['utterances'][1]['expected_role']=''
    assert not evaluate(c,r,'audio-a')['validated']
