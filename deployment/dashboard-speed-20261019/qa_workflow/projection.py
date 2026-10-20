"""One final-decision representation for API counts, pages and details."""
import json
import math
from copy import deepcopy

STATES=('finalized','awaiting_adjudication','processing_recovery','persistence_repair','non_gradable')


def grade_of(row):
    try:
        grade=json.loads(row.get('grading_json') or '{}')
        return grade if isinstance(grade,dict) else {}
    except (ValueError,TypeError):return {}


def display_criteria(criteria):
    """Repair only the confirmed final-field presentation mismatch, read-only."""
    output=deepcopy(criteria)
    for criterion in output:
        if (criterion.get('status')=='review_required' and criterion.get('result') in {'PASS','FAIL','PARTIAL','PARTIAL_PASS'}
                and criterion.get('rationale')=='Speaker attribution is unresolved; reviewed evidence is required.'):
            criterion['saved_criterion_result']=criterion['result']
            criterion['result']='REVIEW_REQUIRED'
            criterion['api_representation_note']='Final result follows the saved authoritative criterion status; the inconsistent saved result remains preserved.'
    return output


def project(row):
    grade=grade_of(row);saved=row.get('final_result') or row.get('overall_status')
    criteria=grade.get('criteria') or []
    held=[dict(criterion_id=c['criterion_id'],rule=c.get('rule'),conditional=c.get('conditional'),
               reason=c.get('rationale') or c.get('reason') or 'Criterion evidence requires review',
               semantic_reason=(c.get('semantic_validation') or {}).get('reason_code'))
          for c in criteria if c.get('status')=='review_required']
    manual=row.get('decision_source')=='manual'
    finite=(type(row.get('qa_score')) in (int,float) and math.isfinite(row['qa_score']) and 0<=row['qa_score']<=100)
    if manual and saved in {'PASS','FAIL'}:state='finalized'
    elif saved in {'NON_GRADABLE','HANGUP'}:state='non_gradable'
    elif saved in {'PASS','FAIL'}:
        state='finalized' if finite and row.get('overall_status')==saved else 'persistence_repair'
        if state=='finalized' and row.get('grading_status') is not None and row['grading_status']!=saved:
            state='persistence_repair'
        if state=='finalized' and grade.get('overall_status') is not None and grade['overall_status']!=saved:
            state='persistence_repair'
        if state=='finalized' and 'score' in grade:
            value=grade['score']
            if type(value) not in (int,float) or not math.isfinite(value) or not math.isclose(value,row['qa_score'],rel_tol=1e-7,abs_tol=.0001):
                state='persistence_repair'
    elif not criteria:state='processing_recovery'
    else:state='awaiting_adjudication'
    reasons=[c['reason'] for c in held]
    if state=='processing_recovery':reasons=[row.get('processing_error') or grade.get('processing_error') or row.get('review_reason') or 'No criterion-level grade is available']
    if state=='persistence_repair':reasons=['Saved final decision conflicts with its authoritative status or numeric score; inspect persistence before finalizing.']
    score=row.get('human_score') if manual and 'human_score' in row else row.get('qa_score')
    warnings=[]
    if not manual and state=='finalized':
        if row.get('automated_result') is not None and row['automated_result']!=saved:
            warnings.append('The stored automatic-result snapshot differs from the current authoritative grade; it is retained for investigation.')
        if row.get('automated_score') is not None:
            value=row['automated_score']
            if type(value) not in (int,float) or not math.isfinite(value) or not math.isclose(value,row['qa_score'],rel_tol=1e-7,abs_tol=.0001):
                warnings.append('The stored automatic-score snapshot differs from the current authoritative grade; it is retained for investigation.')
    return dict(evaluation_id=row['evaluation_id'],call_group_id=row.get('call_group_id'),
                qa_decision=saved if state=='finalized' else None,decision_status=state,
                qa_score=score,automated_score=row.get('automated_score'),internal_result=grade.get('overall_status') or row.get('overall_status'),
                decision_source=row.get('decision_source') or 'automatic',regrade_status=row.get('regrade_status'),
                regraded_at=row.get('regraded_at'),rubric_version=grade.get('rubric_version') or row.get('rubric_version'),
                program=grade.get('program'),held_criteria=held,reasons=reasons,consistency_warnings=warnings,
                automated_score_lower_bound=grade.get('score_lower_bound'),automated_score_upper_bound=grade.get('score_upper_bound'))
