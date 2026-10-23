import copy
import pytest
from debt_decision_validation import validate_debt_decision
from evidence_timestamps import validate_criterion_evidence
from program_calibration import _prompt
from calibration_profiles.debt import PROFILE


def example(kind, answer=None, status='partial'):
    common = dict(ingestion_id=9, recording_id='policy-fixture', speaker_role_reviewed=True,
                  speaker='Agent', speaker_id='a', speaker_role='agent')
    question = ('Do you have any personal loans or payday loans, anything like that?' if kind=='loans'
                else 'Are you making minimum payments or more than minimum?')
    answer = answer if answer is not None else ('No.' if kind=='loans' else 'More than minimum.')
    segments = [dict(common, start=0, end=4, text='Are you currently enrolled in a debt relief program?'),
                dict(common, start=5, end=6, text='No.', speaker='Customer', speaker_id='c', speaker_role='homeowner'),
                dict(common, start=8, end=12, text=question),
                dict(common, start=13, end=14, text=answer, speaker='Customer', speaker_id='c', speaker_role='homeowner')]
    cid = 'DEBT_UNSECURED_LOAN_AMOUNT' if kind=='loans' else 'DEBT_PAYMENT_STATUS'
    item,error = validate_criterion_evidence(dict(criterion_id=cid, status=status,
        rationale='Old wording penalty', evidence=[{'excerpt': question}]), segments, 30)
    assert error is None
    return item, dict(timestamp_segments=segments, transcript_complete=True, transcript_status='completed'), {
        'current_enrollment': {'value':'no'}, 'payment_status': {'value':'current'}}


@pytest.mark.parametrize('kind', ['loans','payments'])
@pytest.mark.parametrize('status', ['pass','partial','fail','review_required'])
def test_semantics_preserve_reviewed_facts_and_audit_original_decision(kind,status):
    item,metadata,answers=example(kind,status=status)
    before=copy.deepcopy((item,metadata,answers))
    result=validate_debt_decision(item,[],answers,metadata,30)
    assert result['status']=='pass'
    assert result['model_decision']['status']==status
    assert result['rule_validation']['policy']=='debt-flexible-script-v6'
    assert result['evidence'][0]['speaker_role']=='homeowner'
    assert result['evidence'][0]['question_context']['speaker_role']=='agent'
    assert (item,metadata,answers)==before


@pytest.mark.parametrize('answer', ['Yes.', 'No, except a loan.', 'No, not really.',
    'I have a car loan.', '15000', 'Unknown.'])
def test_loan_affirmatives_qualifiers_and_collateral_are_never_assumed_eligible(answer):
    item,metadata,answers=example('loans',answer,status='review_required')
    assert validate_debt_decision(item,[],answers,metadata,30)['status']=='review_required'


@pytest.mark.parametrize('answer', ['Yes.', 'No.', 'Sometimes.', 'Behind.',
    'More than minimum, except last month.', 'I think so.'])
def test_ambiguous_or_behind_payments_never_gain_current_status(answer):
    item,metadata,answers=example('payments',answer,status='review_required')
    assert validate_debt_decision(item,[],answers,metadata,30)['status']=='review_required'


@pytest.mark.parametrize('kind', ['loans','payments'])
@pytest.mark.parametrize('change', ['unreviewed','unknown','same_voice','wrong_recording',
    'late','overlap','invalid_time','no_evidence','wrong_question','branch_unknown','enrolled'])
def test_leniency_never_bypasses_identity_source_timing_or_branch_guards(kind,change):
    item,metadata,answers=example(kind,status='review_required');s=metadata['timestamp_segments']
    if change=='unreviewed':s[3]['speaker_role_reviewed']=False
    elif change=='unknown':s[3]['speaker_role']='unknown'
    elif change=='same_voice':s[3]['speaker_id']='a'
    elif change=='wrong_recording':s[3]['recording_id']='other'
    elif change=='late':s[3].update(start=28,end=29)
    elif change=='overlap':s[3].update(start=11,end=13)
    elif change=='invalid_time':s[3]['end']=s[3]['start']
    elif change=='no_evidence':item.update(evidence=[],evidence_verified=False)
    elif change=='wrong_question':s[2]['text']='Do you have any loans or income?'
    elif change=='branch_unknown':answers['current_enrollment']['value']='unknown'
    elif change=='enrolled':answers['current_enrollment']['value']='yes'
    assert validate_debt_decision(item,[],answers,metadata,30)['status']=='review_required'


def test_payment_branch_conflict_is_not_overridden():
    item,metadata,answers=example('payments',status='review_required')
    answers['payment_status']['value']='behind'
    assert validate_debt_decision(item,[],answers,metadata,30)['status']=='review_required'


def test_policy_prompt_keeps_missing_disclosures_and_evidence_uncertainty():
    assert PROFILE.version.endswith('-v7-question-credit')
    assert sum(c.points for c in PROFILE.criteria)==100
    _,metadata,_=example('payments')
    prompt=_prompt(PROFILE,'synthetic',metadata,'COMPLETE_CALL')
    assert 'grade meaning, not verbatim wording' in prompt
    assert 'Missing mandatory disclosures and real omissions are not excused' in prompt
    assert 'Never invent evidence or target a pass rate' in prompt
    assert 'Do not invent eligibility thresholds' in prompt
