import json
from calibration_profiles.debt import PROFILE
from final_result import determine_final_result
import program_calibration as calibration
from test_program_calibrations import response_for, install_response, metadata


def run(monkeypatch, failed=(), pending=None, fabricated=False):
    response=response_for(PROFILE)
    body=json.loads(response.choices[0].message.content)
    for row in body['criteria']:
        if row['criterion_id'] in {'DEBT_ENROLLED_PROVIDER','DEBT_COMPARE_INTEREST','DEBT_ENROLLED_UNSETTLED_AMOUNT','DEBT_SAVINGS_TIMELINE'}:
            row.update(status='not_applicable',evidence='')
        if row['criterion_id'] in failed:
            row.update(status='fail',evidence='The agent gave an incorrect answer')
        if row['criterion_id']==pending:
            row.update(status='review_required',evidence='')
        if fabricated and row['status']!='not_applicable':
            row['evidence']='This quote does not occur anywhere in the transcript'
    response.choices[0].message.content=json.dumps(body)
    install_response(monkeypatch,response)
    text=metadata('DEBT')['timestamp_segments'][0]['text']
    return calibration.grade_program_call(text,metadata('DEBT'))


def test_weighted_profile_totals_and_optional_wording():
    weights={c.criterion_id:c.points for c in PROFILE.criteria}
    assert sum(weights.values())==100
    assert weights['DEBT_DATA_ACCURACY']==15
    assert weights['DEBT_BRANCH_ACCURACY']==10
    assert weights['DEBT_DISQUALIFICATION_ACCURACY']==10
    assert weights['DEBT_INCOME']==7
    assert weights['DEBT_PAYMENT_STATUS']==3
    assert weights['DEBT_MONTHS_BEHIND']==2
    assert weights['DEBT_SAVINGS_TIMELINE']==0
    assert not any(c.approved_auto_fail for c in PROFILE.criteria)


def test_applicable_points_exclude_conditional_branch_and_optional_wording(monkeypatch):
    result=run(monkeypatch)
    applicable=[c for c in result['criteria'] if c['status']!='not_applicable' and c['points']>0]
    assert result['score']==100
    assert sum(c['points'] for c in applicable)<100
    assert all(c['status']=='not_applicable' for c in result['criteria'] if c['criterion_id'] in {'DEBT_ENROLLED_PROVIDER','DEBT_COMPARE_INTEREST','DEBT_ENROLLED_UNSETTLED_AMOUNT','DEBT_SAVINGS_TIMELINE'})


def test_weighting_can_change_outcome_without_changing_threshold(monkeypatch):
    failed={'DEBT_DATA_ACCURACY','DEBT_BRANCH_ACCURACY','DEBT_DISQUALIFICATION_ACCURACY','DEBT_INCOME','DEBT_EMAIL'}
    result=run(monkeypatch,failed)
    applicable=[c for c in result['criteria'] if c['status']!='not_applicable' and c['points']>0]
    earned=sum(c['points'] for c in applicable if c['status']=='pass')
    available=sum(c['points'] for c in applicable)
    equal_score=100*sum(c['status']=='pass' for c in applicable)/len(applicable)
    assert result['score']==round(earned/available*100,2)
    assert determine_final_result(equal_score)=='PASS'
    assert result['overall_status']=='FAIL'
    print(f'Controlled comparison: equal={equal_score:.2f}/PASS; weighted={result["score"]}/FAIL; earned={earned}/{available}')


def test_pending_review_still_blocks_numeric_score(monkeypatch):
    result=run(monkeypatch,pending='DEBT_RECORDED_LINE')
    assert result['overall_status']=='REVIEW_REQUIRED'
    assert result['score'] is None
    assert result['review_required'] is True


def test_fabricated_evidence_cannot_earn_weighted_pass(monkeypatch):
    result=run(monkeypatch,fabricated=True)
    assert result['overall_status']=='REVIEW_REQUIRED'
    assert result['score'] is None
    assert any(c['status']=='review_required' for c in result['criteria'])
