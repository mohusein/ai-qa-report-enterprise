from copy import deepcopy
from calibration_profiles.idrdebt import PROFILE
from transcript_hold_review import snapshot_profile, apply_candidates


def test_owner_minimum_does_not_migrate_historical_weights_or_other_rules():
    historical={'criteria':[{'criterion_id':c.criterion_id,'points':1} for c in PROFILE.criteria]}
    original=deepcopy(historical)
    local=snapshot_profile(PROFILE,historical)
    assert len(local.criteria)==18 and sum(c.points for c in local.criteria)==18
    assert historical==original
    rule=next(c.rule for c in local.criteria if c.criterion_id=='IDRDEBT_DISQUALIFICATION_ACCURACY')
    assert '$10,000' in rule and 'inclusive minimum' in rule and 'fail1' in rule
    assert 'unsecured-debt exclusions' in rule and 'agent eligibility claim alone is not proof' in rule.lower()


def test_sterling_minimum_does_not_turn_unknown_customer_branch_into_qualification():
    cid='IDRDEBT_DISQUALIFICATION_ACCURACY'
    grade={'program':'IDRDEBT','criteria':[{'criterion_id':cid,'status':'review_required','points':1,'points_earned':None}]}
    proposed={'criterion_id':cid,'status':'pass','points_earned':1,'evidence':[],
              'rationale':'The agent said the caller qualified.'}
    _,changes,blocked=apply_candidates(grade,[proposed],{},[],'',{cid:{'supported':True}})
    assert not changes and blocked[cid]=='qualification_branch_unresolved'
