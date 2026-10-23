import pytest
from criterion_credit import question_credit, finalize_question_credit

@pytest.mark.parametrize('status,earned,expected', [('pass',1,'pass'),('partial',None,'pass'),('fail',0,'fail'),('review_required',5,'review_required'),('not_applicable',5,'not_applicable'),('fail',1,'review_required'),('pass',0,'review_required'),('pass',6,'review_required'),('pass',True,'review_required'),('pass',float('nan'),'review_required')])
def test_binary_credit_preserves_points_and_safeguards(status,earned,expected):
    item={'status':status,'points':5,'points_earned':earned}
    result=finalize_question_credit(item)
    assert result['status']==expected
    if expected=='pass':
        assert result['points_earned']==(2.5 if status=='partial' else earned)
    elif expected in {'review_required','not_applicable'}:
        assert result['points_earned'] is None


def test_provider_contract_requests_binary_status_and_explicit_credit():
    from grading_contract import response_format
    from calibration_profiles.debt import PROFILE
    schema=response_format(PROFILE)['json_schema']['schema']['properties']['criteria']['items']
    for shape in schema['anyOf']:
        assert 'partial' not in shape['properties']['status']['enum']
        assert 'points_earned' in shape['required']


def test_program_score_uses_one_point_without_inflation(monkeypatch):
    import json
    import program_calibration as calibration
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for, install_response, metadata
    response=response_for(PROFILE)
    body=json.loads(response.choices[0].message.content)
    target=next(row for row in body['criteria'] if row['criterion_id']=='DEBT_RECORDED_LINE')
    target.update(status='pass',points_earned=1)
    response.choices[0].message.content=json.dumps(body)
    install_response(monkeypatch,response)
    meta=metadata('DEBT')
    result=calibration.grade_program_call(meta['timestamp_segments'][0]['text'],meta)
    criterion=next(row for row in result['criteria'] if row['criterion_id']=='DEBT_RECORDED_LINE')
    assert criterion['status']=='pass'
    assert criterion['points_earned']==1
    applicable=[row for row in result['criteria'] if row['status']!='not_applicable' and row['points']>0]
    assert result['score']==round(100*sum(row['points_earned'] for row in applicable)/sum(row['points'] for row in applicable),2)
    assert result['score']<100

def test_scorecard_counts_positive_credit_as_pass_without_inflating_percentage():
    import ast
    import json
    from pathlib import Path
    tree=ast.parse(Path('api/main.py').read_text())
    function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='_scorecard_summary')
    scope={'json':json,'question_credit':question_credit}
    exec(compile(ast.Module(body=[function],type_ignores=[]),'scorecard','exec'),scope)
    rows=[{'grading_json':json.dumps({'criteria':[{'criterion_id':'question','status':status,'points':5,'points_earned':earned}]})} for status,earned in [('pass',1),('partial',None),('review_required',5),('fail',1)]]
    result=scope['_scorecard_summary'](rows)[0]
    assert result['passed']==2
    assert result['partial']==0
    assert result['review']==2
    assert result['percent']==17.5
