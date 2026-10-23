"""Read-only, redacted, fixed-cohort QA backlog measurements. No provider calls."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import math
import importlib.util
from functools import lru_cache

VERSION = 'review-recovery-v1'
FINAL = {'PASS', 'FAIL', 'PARTIAL_PASS'}
SEMANTIC_CODES = {'incorrect_rule_application', 'unsupported_applicability', 'unresolved_uncertainty',
                  'missing_evidence', 'wrong_speaker', 'unrelated_evidence', 'unknown_speaker_role'}
VALIDATION_CODES = {'invalid_status', 'missing_applicability_reason', 'invalid_evidence_format',
                    'excerpt_mismatch', 'missing_positive_evidence', 'unverified_omission',
                    'unknown_speaker_role', 'insufficient_evidence', 'invalid_timestamp',
                    'timestamp_out_of_range', 'wrong_speaker'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(',', ':')).encode()).hexdigest()


def manual(row):
    return (row.get('decision_source') == 'manual' or bool(row.get('reviewed'))
            or row.get('review_status') == 'reviewed')


def evaluation_fingerprint(row):
    """Guard all saved grading inputs/decisions, excluding retry bookkeeping."""
    return digest({k: v for k, v in dict(row).items()
                   if k not in ('regrade_status', 'regrade_error', 'regraded_at')})


def validate_cohort(report):
    calls = report['cohort']
    tokens = [c['call_token'] for c in calls]
    ids = [c['evaluation_id'] for c in calls]
    if (report.get('version') != VERSION or len(tokens) != len(set(tokens))
            or len(ids) != len(set(ids))
            or report.get('cohort_sha256') != digest(sorted(tokens))):
        raise ValueError('Invalid or duplicate fixed cohort identities')
    return calls


def reason_code(item):
    """Never expose free text, which may contain customer speech or identities."""
    semantic = item.get('semantic_validation')
    exact = semantic.get('reason_code') if isinstance(semantic, dict) else None
    exact_map = {'incorrect_rule_application': 'rule_interpretation',
                 'unsupported_applicability': 'applicability_unresolved',
                 'unresolved_uncertainty': 'ambiguous', 'missing_evidence': 'missing_evidence',
                 'wrong_speaker': 'speaker_unresolved', 'unknown_speaker_role': 'speaker_unresolved',
                 'unrelated_evidence': 'unrelated_evidence'}
    if exact in exact_map:
        return exact_map[exact]
    text = ' '.join(str(item.get(k) or '') for k in (
        'evidence_validation_code', 'evidence_validation_reason',
        'evidence_validation_warning', 'rationale', 'reason', 'review_reason',
        'processing_error', 'summary')).lower()
    for code, pattern in (
        ('speaker_unresolved', r'speaker|attribution|role|original agent'),
        ('unverified_omission', r'omission|absence|absent|did not|not asked|not mentioned'),
        ('branch_unresolved', r'branch|conditional|enroll'),
        ('excerpt_mismatch', r'excerpt|timestamp|quot(?:e|ed)|evidence.*valid'),
        ('routing_unresolved', r'calibration|unmapped|program'),
        ('technical_error', r'error|timeout|ratelimit|invalid.*json|response.*fail'),
        ('applicability_unresolved', r'applicab'),
        ('ambiguous', r'ambigu|uncertain|unclear|insufficient'),
    ):
        if re.search(pattern, text):
            return code
    return 'other_unresolved'


def validation_code(item):
    code = item.get('evidence_validation_code')
    if isinstance(code, str) and code in VALIDATION_CODES:
        return code
    warning = str(item.get('evidence_validation_warning') or item.get('evidence_validation_reason') or '').lower()
    if 'uniquely' in warning or 'not found in any referenced' in warning:
        return 'excerpt_mismatch'
    if 'positive criterion' in warning:
        return 'missing_positive_evidence'
    if 'omission' in warning:
        return 'unverified_omission'
    if warning == 'unknown_speaker_role':
        return 'unknown_speaker_role'
    return 'other_validation' if warning else None


@lru_cache(maxsize=1)
def _projection_module():
    path = Path(__file__).resolve().parent/'deployment'/'dashboard-speed-20261019'/'qa_workflow'/'projection.py'
    spec = importlib.util.spec_from_file_location('_qa_backlog_projection', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def decision_projection(row):
    try:
        return _projection_module().project(row)
    except (TypeError, KeyError, AttributeError):
        return {'decision_status': 'processing_recovery', 'qa_decision': None}


def snapshot(rows):
    calls, seen = [], set()
    for row in rows:
        identity = row.get('call_group_id') or row.get('call_uuid')
        if not identity or identity in seen:
            raise ValueError('A unique call/group identity is required for every evaluation')
        seen.add(identity)
        try:
            grade = json.loads(row.get('grading_json') or '{}')
            if not isinstance(grade, dict):
                grade = {}
        except (TypeError, ValueError):
            grade = {}
        raw_criteria = grade.get('criteria')
        pending = [c for c in (raw_criteria if isinstance(raw_criteria, list) else []) if isinstance(c, dict)
                   and str(c.get('status', '')).upper() == 'REVIEW_REQUIRED']
        projected = decision_projection(row)
        state = (projected['qa_decision'] or
                 ('NON_GRADABLE' if projected['decision_status'] == 'non_gradable' else 'REVIEW_REQUIRED'))
        reasons = sorted({reason_code(c) for c in pending})
        if state == 'REVIEW_REQUIRED' and not reasons:
            reasons = [reason_code({**grade, **row})]
        calls.append({
            'call_token': digest(identity), 'evaluation_id': row['evaluation_id'],
            'grading_sha256': digest(row.get('grading_json')),
            'evaluation_sha256': evaluation_fingerprint(row),
            'manual': manual(row), 'state': state,
            'unresolved_criteria': len(pending),
            'stored_state': row.get('overall_status'), 'stage': projected['decision_status'],
            'program': str(row.get('calibration_program') or 'UNKNOWN'),
            'source': str(row.get('source_dialer') or 'UNKNOWN'),
            'rubric_version': row.get('rubric_version') or grade.get('rubric_version'),
            'rule_version_consistent': not (row.get('rubric_version') and grade.get('rubric_version')
                                            and row['rubric_version'] != grade['rubric_version']),
            'saved_score': row.get('qa_score'),
            'grading_version': row.get('grading_version'),
            'regrade_status': row.get('regrade_status'),
            'processing_error_code': _safe_error_code(row.get('processing_error')),
            'reasons': reasons,
            'criteria': sorted({str(c.get('criterion_id') or c.get('key') or 'unknown') for c in pending}),
            'criterion_reasons': sorted({(str(c.get('criterion_id') or c.get('key') or 'unknown'), reason_code(c)) for c in pending}),
            'validation_codes': sorted({code for c in pending if (code := validation_code(c))}),
            'semantic_codes': sorted({code for c in pending if isinstance(c.get('semantic_validation'), dict)
                                      and isinstance(code := c['semantic_validation'].get('reason_code'), str)
                                      and code in SEMANTIC_CODES}),
            'transcript_missing': not bool(str(row.get('transcription_text') or '').strip()),
        })
    calls.sort(key=lambda c: c['call_token'])
    result = {'version': VERSION, 'captured_at': datetime.now(timezone.utc).isoformat(),
              'cohort_sha256': digest([c['call_token'] for c in calls]), 'cohort': calls}
    result['summary'] = summarize(calls)
    return result


def _safe_error_code(value):
    """Classify provider failures without copying potentially private messages."""
    text = str(value or '').lower()
    for code, pattern in (
        ('provider_quota_exhausted', r'insufficient_quota|quota|billing|credit'),
        ('provider_rate_limited', r'rate.?limit|too many requests|429'),
        ('provider_timeout', r'timeout|timed out'),
        ('provider_connection_error', r'connection|connecterror'),
        ('invalid_provider_response', r'json|schema|parse|invalid.*response'),
    ):
        if re.search(pattern, text):
            return code
    return 'processing_error' if text else None


def summarize(calls):
    dimensions = {k: Counter() for k in ('program', 'source', 'version', 'stage', 'reason', 'validation', 'semantic',
                                         'criterion', 'criterion_reason', 'overlap')}
    states = Counter()
    for c in calls:
        state = 'MANUAL' if c['manual'] else c['state']
        states[state] += 1
        for dim, value in [('program', c['program']), ('source', c['source']),
                           ('version', c['rubric_version'] or 'NONE'), ('stage', c.get('stage','unknown'))]:
            dimensions[dim][(value, state)] += 1
        if c['manual'] or c['state'] != 'REVIEW_REQUIRED':
            continue
        dimensions['reason'].update(c['reasons'])
        dimensions['validation'].update((c['program'], code) for code in c.get('validation_codes', []))
        dimensions['semantic'].update((c['program'], code) for code in c.get('semantic_codes', []))
        dimensions['criterion'].update((c['program'], k) for k in c['criteria'])
        dimensions['criterion_reason'].update((c['program'], *k) for k in c['criterion_reasons'])
        dimensions['overlap'][tuple(c['reasons'])] += 1
    final = sum(not c['manual'] and c['state'] in FINAL for c in calls)
    held_final = sum(not c['manual'] and c['state'] in FINAL and c.get('unresolved_criteria', 0) > 0 for c in calls)
    return {'unique_calls': len(calls), 'states': dict(states), 'automatic_final': final,
            'historical_final_with_unresolved_criteria': held_final,
            'automatic_final_with_complete_criteria': final-held_final,
            'automatic_coverage': final / len(calls) if calls else None,
            'transcript_missing': sum(c['transcript_missing'] for c in calls),
            'dimensions': {dim: [{'key': key, 'calls': n} for key, n in counts.most_common()]
                           for dim, counts in dimensions.items()}}


def compare(baseline, candidate):
    validate_cohort(baseline)
    validate_cohort(candidate)
    expected = {c['call_token']: c for c in baseline['cohort']}
    actual = {c['call_token']: c for c in candidate['cohort']}
    if set(expected) != set(actual):
        raise ValueError('Cohort changed; exclusions must remain in the fixed denominator')
    newly_final = sum(not actual[k]['manual'] and actual[k]['state'] in FINAL
                      and expected[k]['state'] not in FINAL for k in expected)
    regressed = sum(not expected[k]['manual'] and expected[k]['state'] in FINAL
                    and (actual[k]['manual'] or actual[k]['state'] not in FINAL) for k in expected)
    transitions = Counter(('MANUAL' if expected[k]['manual'] else expected[k]['state'],
                           'MANUAL' if actual[k]['manual'] else actual[k]['state']) for k in expected)
    return {'cohort_sha256': baseline['cohort_sha256'], 'denominator': len(expected),
            'before': summarize(list(expected.values())), 'after': summarize(list(actual.values())),
            'newly_final': newly_final,
            'regressed_final': regressed,
            'transitions': [{'before': a, 'after': b, 'calls': n}
                            for (a, b), n in sorted(transitions.items())],
            'remaining_exceptions': [c for c in candidate['cohort']
                                     if c['manual'] or c['state'] not in FINAL],
            'accuracy': {'trusted_labels': 0, 'agreement': None, 'false_pass': None,
                         'false_fail': None, 'critical_errors': None,
                         'reason': 'Independent reference decisions are required'}}


def validation_metrics(candidate, references):
    """Holdout-only accuracy; model agreement and manual outcomes aren't predictions."""
    calls = {c['call_token']: c for c in candidate['cohort']}
    totals = Counter()
    def interval(successes, count):
        if not count:
            return None
        z = 1.959963984540054
        p = successes / count
        middle = (p + z*z/(2*count))/(1+z*z/count)
        half = z*math.sqrt(p*(1-p)/count+z*z/(4*count*count))/(1+z*z/count)
        return [max(0, middle-half), min(1, middle+half)]
    seen = set()
    for ref in references:
        token = ref['call_token']
        if token in seen:
            raise ValueError('Duplicate reference call')
        seen.add(token)
        call = calls.get(token)
        if (call is None or ref.get('reference_source') != 'independently_adjudicated'
                or ref.get('split') != 'holdout' or ref.get('decision') not in ('PASS','FAIL')):
            totals['excluded_references'] += 1
            continue
        totals['trusted_holdout'] += 1
        if call['manual'] or call['state'] not in FINAL:
            totals['no_automatic_prediction'] += 1
            continue
        predicted = 'PASS' if call['state'] == 'PARTIAL_PASS' else call['state']
        truth = ref['decision']
        totals['predictions'] += 1
        totals['agreement'] += predicted == truth
        totals['reference_' + truth.lower()] += 1
        totals['false_pass'] += predicted == 'PASS' and truth == 'FAIL'
        totals['false_fail'] += predicted == 'FAIL' and truth == 'PASS'
        totals['critical_errors'] += predicted == 'PASS' and ref.get('critical_failure') is True
    return {'counts': dict(totals), 'agreement': totals['agreement']/totals['predictions'] if totals['predictions'] else None,
            'agreement_95pct_wilson': interval(totals['agreement'], totals['predictions']),
            'false_pass_rate': totals['false_pass']/totals['reference_fail'] if totals['reference_fail'] else None,
            'false_fail_rate': totals['false_fail']/totals['reference_pass'] if totals['reference_pass'] else None,
            'critical_errors': totals['critical_errors'] if totals['predictions'] else None}


def capture(conn, cohort=None):
    if cohort is None:
        rows = conn.execute("""SELECT e.* FROM CallEvaluations e
            WHERE EXISTS (SELECT 1 FROM IngestedRecordings r
              WHERE r.call_group_id=e.call_group_id AND UPPER(r.raw_disposition)='XFER')
            ORDER BY e.evaluation_id""").fetchall()
    else:
        validate_cohort(cohort)
        ids = [c['evaluation_id'] for c in cohort['cohort']]
        rows = []
        # Keep large frozen cohorts portable to SQLite parameter limits.
        for start in range(0, len(ids), 500):
            batch = ids[start:start+500]
            rows.extend(conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id IN ('+
                                     ','.join('?' for _ in batch)+') ORDER BY evaluation_id', tuple(batch)).fetchall())
    result = snapshot([dict(row) for row in rows])
    from timestamp_regrade import _source_fingerprint
    group_by_id = {r['evaluation_id']: r['call_group_id'] for r in rows}
    for call in result['cohort']:
        call['source_sha256'] = _source_fingerprint(conn, group_by_id[call['evaluation_id']])
    if cohort is not None and result['cohort_sha256'] != cohort['cohort_sha256']:
        raise ValueError('Frozen cohort identity changed or disappeared; do not drop exceptions')
    result['pipeline_recordings'] = [dict(r) for r in conn.execute(
        'SELECT source,status,COUNT(*) AS count FROM IngestedRecordings GROUP BY source,status').fetchall()]
    result['pipeline_groups'] = [dict(r) for r in conn.execute(
        'SELECT group_status,COUNT(*) AS count FROM CallGroups GROUP BY group_status').fetchall()]
    # The transfer recovery denominator is deliberately narrower than the entire
    # pipeline. Keep every other population visible without summing unlike units.
    result['pipeline_evaluations'] = snapshot([dict(r) for r in conn.execute(
        'SELECT * FROM CallEvaluations ORDER BY evaluation_id').fetchall()])['summary']
    result['pipeline_reconciliation'] = dict(conn.execute('''SELECT
        (SELECT COUNT(*) FROM IngestedRecordings) AS recording_rows,
        (SELECT COUNT(*) FROM CallGroups) AS group_rows,
        (SELECT COUNT(*) FROM CallEvaluations) AS evaluation_rows,
        (SELECT COUNT(*) FROM IngestedRecordings WHERE call_group_id IS NULL OR call_group_id='') AS ungrouped_recordings,
        (SELECT COUNT(*) FROM CallGroups g WHERE NOT EXISTS
            (SELECT 1 FROM CallEvaluations e WHERE e.call_group_id=g.call_group_id)) AS groups_without_evaluation,
        (SELECT COUNT(*) FROM CallGroups g WHERE EXISTS
            (SELECT 1 FROM IngestedRecordings r WHERE r.call_group_id=g.call_group_id AND UPPER(r.raw_disposition)='XFER')
            AND NOT EXISTS (SELECT 1 FROM CallEvaluations e WHERE e.call_group_id=g.call_group_id)) AS transfer_groups_without_evaluation,
        (SELECT COUNT(*) FROM CallEvaluations e WHERE NOT EXISTS
            (SELECT 1 FROM IngestedRecordings r WHERE r.call_group_id=e.call_group_id AND UPPER(r.raw_disposition)='XFER')) AS evaluations_outside_transfer_population
        ''').fetchone())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, help='New private redacted baseline file')
    parser.add_argument('--cohort', help='Measure these same frozen call identities, including exclusions')
    args = parser.parse_args()
    from db import get_connection
    conn = get_connection()
    try:
        if conn.backend == 'postgres':
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        else:
            conn.execute('PRAGMA query_only=ON')
        frozen = json.loads(Path(args.cohort).read_text(encoding='utf-8-sig')) if args.cohort else None
        report = capture(conn, frozen)
        if frozen is not None:
            report['comparison'] = compare(frozen, report)
        with Path(args.output).open('x', encoding='utf-8') as out:
            json.dump(report, out, sort_keys=True)
        print(json.dumps(report['summary']))
    finally:
        conn.rollback()
        conn.close()


if __name__ == '__main__':
    main()
