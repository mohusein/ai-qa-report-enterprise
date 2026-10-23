"""Plan and operate bounded recovery jobs. Planning never accesses a provider or writes a DB."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from review_backlog import VERSION, FINAL, digest, manual, snapshot, validate_cohort, compare, validation_metrics, evaluation_fingerprint


def rule_version_available(call):
    from calibration_profiles import PROFILES
    profile = PROFILES.get(call.get('program'))
    return bool(profile and call.get('rubric_version') == profile.version
                and call.get('rule_version_consistent') is not False)


def plan(baseline, *, max_calls=5, exclude_programs=()):
    validate_cohort(baseline)
    if type(max_calls) is not int or not 1 <= max_calls <= 5000:
        raise ValueError('Choose 1..5000 calls; default canary is five')
    exclude_programs = sorted({str(p).strip().upper() for p in exclude_programs})
    if any(p not in ('DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA') for p in exclude_programs):
        raise ValueError('Unknown excluded recovery program')
    eligible, excluded = [], Counter()
    for c in baseline['cohort']:
        reason = ('excluded_program' if c['program'] in exclude_programs
                  else 'manual' if c['manual'] else 'already_final' if c['state'] in ('PASS', 'FAIL', 'PARTIAL_PASS')
                  else 'non_gradable' if c['state'] in ('NON_GRADABLE', 'HANGUP')
                  else 'unsupported_program' if c['program'] not in ('DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA')
                  else 'missing_transcript' if c['transcript_missing']
                  else 'rule_version_unavailable' if not rule_version_available(c) else None)
        if reason:
            excluded[reason] += 1
        else:
            eligible.append(c)
    # Deterministic stratification by program and reason; no outcome-based cherry-picking.
    eligible.sort(key=lambda c: c['call_token'])
    selected, programs = [], set()
    # Guarantee program coverage first when the pilot ceiling permits it. Taking
    # the first distinct (program, reason) tuples alone can spend the entire pilot
    # on one program whose smallest hashes have many different reason sets.
    for c in eligible:
        if c['program'] not in programs and len(selected) < max_calls:
            selected.append(c)
            programs.add(c['program'])
    chosen = {c['call_token'] for c in selected}
    strata = {(c['program'], tuple(c['reasons'])) for c in selected}
    for c in eligible:
        key = (c['program'], tuple(c['reasons']))
        if c['call_token'] not in chosen and key not in strata and len(selected) < max_calls:
            selected.append(c)
            strata.add(key)
    chosen = {c['call_token'] for c in selected}
    selected += [c for c in eligible if c['call_token'] not in chosen][:max_calls-len(selected)]
    result = {'version': VERSION, 'cohort_sha256': baseline['cohort_sha256'],
              'denominator': len(baseline['cohort']), 'eligible': len(eligible),
              'exclusions': dict(excluded), 'deferred': len(eligible)-len(selected),
              'exclude_programs': exclude_programs,
              'calls': selected, 'max_attempts': 2, 'max_requests_per_attempt': 3,
              'max_units_per_attempt': 200000,
              'request_ceiling': len(selected)*6, 'unit_ceiling': len(selected)*400000,
              'concurrency': 1}
    result['manifest_sha256'] = digest(result)
    return result


def validate_manifest(manifest):
    check = dict(manifest)
    expected = check.pop('manifest_sha256', None)
    calls = manifest.get('calls', [])
    if digest(check) != expected or manifest.get('version') != VERSION:
        raise ValueError('Invalid recovery manifest')
    excluded_programs = manifest.get('exclude_programs', [])
    if (not isinstance(excluded_programs, list) or excluded_programs != sorted(set(excluded_programs))
            or any(p not in ('DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA') for p in excluded_programs)):
        raise ValueError('Invalid excluded recovery program scope')
    if (not 0 <= len(calls) <= 5000
            or len({c['evaluation_id'] for c in calls}) != len(calls)
            or len({c['call_token'] for c in calls}) != len(calls)
            or any(type(manifest.get(k)) is not int for k in (
                'denominator', 'eligible', 'deferred', 'max_attempts', 'max_requests_per_attempt',
                'max_units_per_attempt', 'request_ceiling', 'unit_ceiling', 'concurrency'))
            or not manifest['denominator'] >= manifest['eligible'] >= len(calls)
            or manifest['deferred'] != manifest['eligible'] - len(calls)
            or sum(manifest['exclusions'].values()) + manifest['eligible'] != manifest['denominator']
            or manifest['request_ceiling'] != len(calls)*6
            or manifest['unit_ceiling'] != len(calls)*400000
            or manifest['max_attempts'] != 2 or manifest['max_requests_per_attempt'] != 3
            or manifest['max_units_per_attempt'] != 200000 or manifest['concurrency'] != 1):
        raise ValueError('Invalid recovery limits or duplicate calls')
    # A signed/hashable document is not proof that the selected calls are eligible.
    for c in calls:
        if (c['program'] in excluded_programs or c['manual'] or c['state'] in FINAL | {'NON_GRADABLE', 'HANGUP'}
                or c['program'] not in ('DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA') or c['transcript_missing']
                or not rule_version_available(c)):
            raise ValueError('Ineligible recovery manifest call')
    return expected


def create(conn, manifest):
    """Explicit write step, initially paused. Reusing a manifest never duplicates work."""
    from db import utc_now
    expected = validate_manifest(manifest)
    calls = manifest['calls']
    version = VERSION + ':' + expected
    if conn.backend == 'postgres':
        conn.execute('SELECT pg_advisory_xact_lock(48291038)')
    else:
        conn.execute('BEGIN IMMEDIATE')
    try:
        existing = conn.execute('SELECT job_id FROM RegradeJobs WHERE grading_version=? ORDER BY job_id LIMIT 1', (version,)).fetchone()
        if existing:
            conn.commit()
            return existing['job_id']
        active = conn.execute("SELECT COUNT(*) FROM RegradeJobs WHERE status IN ('running','paused')").fetchone()[0]
        if active:
            raise ValueError('Finish or stop the existing job before creating recovery work')
        now = utc_now()
        job = conn.execute('''INSERT INTO RegradeJobs(grading_version,status,batch_size,total_recordings,
            eligible_recordings,created_at,updated_at) VALUES(?,?,?,?,?,?,?) RETURNING job_id''',
            (version, 'paused', 1, manifest['denominator'], len(manifest['calls']), now, now)).fetchone()[0]
        for call in manifest['calls']:
            row = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?', (call['evaluation_id'],)).fetchone()
            if (row is None or manual(dict(row)) or digest(row['grading_json']) != call['grading_sha256']
                    or digest(row['call_group_id'] or row['call_uuid']) != call['call_token']):
                raise ValueError('Baseline changed; recapture and review a new plan')
            current = snapshot([dict(row)])['cohort'][0]
            if (any(current.get(k) != call.get(k) for k in
                    ('manual', 'state', 'program', 'rubric_version', 'transcript_missing'))
                    or (call.get('evaluation_sha256') and current['evaluation_sha256'] != call['evaluation_sha256'])):
                raise ValueError('Baseline changed; recapture and review a new plan')
            from timestamp_regrade import _source_fingerprint
            source_hash = _source_fingerprint(conn, row['call_group_id'])
            if call.get('source_sha256') and call['source_sha256'] != source_hash:
                raise ValueError('Baseline changed; source recordings were edited')
            conn.execute('''INSERT INTO RegradeItems(job_id,evaluation_id,status,previous_grading_version,
                expected_grading_sha256,expected_evaluation_sha256,expected_source_sha256,
                new_grading_version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)''',
                (job, call['evaluation_id'], 'queued', row['grading_version'], call['grading_sha256'],
                 current['evaluation_sha256'], source_hash, version, now))
        conn.commit()
        return job
    except Exception:
        conn.rollback()
        raise


def completion_report(conn, baseline, candidate, job_ids=(), references=()):
    """Private redacted fixed-cohort accounting, including every unresolved call."""
    comparison = compare(baseline, candidate)
    calls = {c['evaluation_id']: c for c in candidate['cohort']}
    items, attempts = [], []
    for job_id in dict.fromkeys(job_ids):
        job = conn.execute('SELECT * FROM RegradeJobs WHERE job_id=?', (job_id,)).fetchone()
        if not job or not job['grading_version'].startswith(VERSION + ':'):
            raise ValueError('Report requires existing controlled recovery jobs')
        job_items = [dict(r) for r in conn.execute('SELECT * FROM RegradeItems WHERE job_id=?', (job_id,)).fetchall()]
        if any(i['evaluation_id'] not in calls for i in job_items):
            raise ValueError('Recovery job contains calls outside the fixed cohort')
        items.extend(job_items)
        attempts.extend(dict(r) for r in conn.execute('SELECT * FROM RegradeAttemptHistory WHERE job_id=?', (job_id,)).fetchall())
    counts = Counter(i['status'] for i in items)
    regraded = {i['evaluation_id'] for i in items if i['status'] in ('completed', 'review_required')}
    # Cohort-wide movement can come from another operator. Pilot acceptance must
    # be tied to unchanged snapshots actually published by the specified jobs.
    attributable = {i['evaluation_id'] for i in items
                   if i['status'] in ('completed', 'review_required')
                   and calls[i['evaluation_id']].get('grading_version') == i['new_grading_version']
                   and calls[i['evaluation_id']]['grading_sha256'] == i['result_grading_sha256']
                   and i.get('result_evaluation_sha256')
                   and calls[i['evaluation_id']].get('evaluation_sha256') == i['result_evaluation_sha256']}
    failed = {i['evaluation_id'] for i in items if i['status'] == 'failed'}
    seconds = sum(max(0, float(a.get('elapsed_seconds') or 0)) for a in attempts)
    started_attempts = sum(i['attempts'] for i in items)
    unaudited_attempts = started_attempts - len(attempts)
    usage = Counter()
    for a in attempts:
        saved_usage = json.loads(a['budget_usage_json'])
        for k in ('requests', 'reserved_units', 'input_tokens', 'generated_tokens', 'usage_missing_requests'):
            usage[k] += saved_usage.get(k, 0)
    per_call = {}
    for item in items:
        per_call[item['evaluation_id']] = item
    exceptions = []
    for c in candidate['cohort']:
        if c['manual'] or c['state'] not in FINAL:
            item = per_call.get(c['evaluation_id'], {})
            exceptions.append({'call_token': c['call_token'], 'evaluation_id': c['evaluation_id'],
                'state': 'MANUAL' if c['manual'] else c['state'], 'program': c['program'],
                'stage': c.get('stage'), 'reasons': c['reasons'], 'semantic_codes': c.get('semantic_codes', []),
                'validation_codes': c.get('validation_codes', []), 'criteria': c['criteria'],
                'transcript_missing': c['transcript_missing'], 'regrade_status': item.get('status'),
                'regrade_error': item.get('error'), 'processing_error_code': c.get('processing_error_code'),
                'rule_version_available': rule_version_available(c)})
    pilot_final_tokens = {calls[i]['call_token'] for i in attributable
                          if not calls[i]['manual'] and calls[i]['state'] in FINAL}
    accuracy = validation_metrics({'cohort': [c for c in candidate['cohort']
                                             if c['call_token'] in pilot_final_tokens]}, references)
    trusted_tokens = {r.get('call_token') for r in references
                      if r.get('reference_source') == 'independently_adjudicated'
                      and r.get('split') == 'holdout' and r.get('decision') in ('PASS', 'FAIL')}
    changed_manual = sum(c['manual'] and c.get('evaluation_sha256', c['grading_sha256']) !=
                         calls[c['evaluation_id']].get('evaluation_sha256', calls[c['evaluation_id']]['grading_sha256'])
                         for c in baseline['cohort'])
    pending = sum(counts[s] for s in ('queued', 'processing', 'retryable_error'))
    acceptance_failures = []
    for condition, reason in (
        (not items, 'pilot_not_executed'), (pending > 0, 'pilot_incomplete'),
        (unaudited_attempts > 0, 'interrupted_attempt_usage_unmeasured'),
        (bool(failed), 'pilot_execution_failures'), (comparison['regressed_final'] > 0, 'final_decision_regression'),
        (changed_manual > 0, 'manual_decision_changed'),
        (not any(c['evaluation_id'] in attributable and c['state'] not in FINAL
                 and calls[c['evaluation_id']]['state'] in FINAL
                 and not calls[c['evaluation_id']]['manual'] for c in baseline['cohort']),
         'no_job_attributable_new_final_decisions'),
        (bool(regraded - attributable), 'published_results_changed_or_unverifiable'),
        (accuracy['counts'].get('predictions', 0) == 0, 'independent_holdout_accuracy_unmeasured'),
        (bool(pilot_final_tokens - trusted_tokens), 'pilot_final_decisions_not_independently_reviewed'),
        (accuracy['agreement'] is not None and accuracy['agreement'] < 1, 'holdout_disagreement'),
        (bool(accuracy['critical_errors']), 'critical_false_pass'),
    ):
        if condition:
            acceptance_failures.append(reason)
    comparison.pop('remaining_exceptions', None)
    original_calls = {c['evaluation_id']: c for c in baseline['cohort']}
    per_call_comparison = [{'call_token': calls[i]['call_token'], 'evaluation_id': i,
        'original_state': original_calls[i]['state'], 'final_state': calls[i]['state'],
        'original_score': original_calls[i].get('saved_score'), 'final_score': calls[i].get('saved_score'),
        'original_rubric_version': original_calls[i]['rubric_version'], 'final_rubric_version': calls[i]['rubric_version'],
        'original_grading_sha256': original_calls[i]['grading_sha256'], 'final_grading_sha256': calls[i]['grading_sha256'],
        'original_unresolved_criteria': original_calls[i].get('unresolved_criteria'),
        'final_unresolved_criteria': calls[i].get('unresolved_criteria'),
        'regrade_status': item['status'], 'regrade_error': item.get('error')}
        for i, item in sorted(per_call.items())]
    return {'comparison': comparison, 'job_ids': list(dict.fromkeys(job_ids)), 'item_counts': dict(counts),
            'regraded_unique_calls': len(regraded), 'failed_unique_calls': len(failed),
            'attributable_published_unique_calls': len(attributable),
            'attempts': len(attempts), 'started_attempts': started_attempts,
            'interrupted_attempts_without_terminal_audit': unaudited_attempts,
            'recorded_usage': dict(usage), 'active_processing_seconds': seconds,
            'call_comparisons': per_call_comparison,
            'calls_per_active_minute': len(regraded)*60/seconds if seconds else None,
            'remaining_exception_count': len(exceptions), 'remaining_exceptions': exceptions,
            'remaining_manual_review_population': sum(not c['manual'] and c['state'] == 'REVIEW_REQUIRED'
                                                      for c in candidate['cohort']),
            'pipeline_reconciliation': candidate.get('pipeline_reconciliation'),
            'pipeline_evaluations': candidate.get('pipeline_evaluations'),
            'pipeline_recordings': candidate.get('pipeline_recordings'),
            'pipeline_groups': candidate.get('pipeline_groups'),
            'accuracy': accuracy, 'acceptance': {'passed': not acceptance_failures,
                'blockers': acceptance_failures, 'required_holdout_agreement': 1.0,
                'pilot_final_decisions_requiring_review': len(pilot_final_tokens),
                'pilot_final_decisions_independently_reviewed': len(pilot_final_tokens & trusted_tokens),
                'maximum_critical_false_pass': 0}}


def repair_storage_failures(conn, job_id, evaluation_ids, *, confirmed_missing_columns, exclude_programs=()):
    """Explicit audited schema repair; never reset attempts, usage or old grades."""
    from db import utc_now
    from timestamp_regrade import recovery_schema_missing, _source_fingerprint
    ids = list(dict.fromkeys(evaluation_ids))
    evidence = sorted(set(confirmed_missing_columns))
    permitted_evidence = {'RegradeItems.'+c for c in ('expected_grading_sha256',
        'expected_evaluation_sha256', 'expected_source_sha256', 'result_grading_sha256',
        'result_evaluation_sha256', 'lease_token', 'budget_usage_json', 'next_attempt_at')}
    permitted_evidence |= {'RegradeAttemptHistory', 'RegradeRepairHistory'}
    if (not ids or any(type(i) is not int for i in ids) or not evidence
            or not set(evidence) <= permitted_evidence):
        raise ValueError('Explicit evaluation allowlist and confirmed missing-column evidence are required')
    if recovery_schema_missing(conn):
        raise ValueError('schema_missing: migrate recovery storage before repairing')
    excluded = {str(p).upper() for p in exclude_programs}
    lock = ' FOR UPDATE' if conn.backend == 'postgres' else ''
    if conn.backend != 'postgres':
        conn.execute('BEGIN IMMEDIATE')
    try:
        job = conn.execute('SELECT * FROM RegradeJobs WHERE job_id=?'+lock, (job_id,)).fetchone()
        if (not job or not job['grading_version'].startswith(VERSION+':')
                or job['status'] not in ('completed', 'paused')):
            raise ValueError('Pause or complete the controlled job before storage repair')
        repaired = 0
        for evaluation_id in ids:
            item = conn.execute('SELECT * FROM RegradeItems WHERE job_id=? AND evaluation_id=?'+lock,
                                (job_id, evaluation_id)).fetchone()
            if not item:
                raise ValueError('Evaluation is outside the controlled repair job')
            prior = conn.execute('''SELECT repair_id FROM RegradeRepairHistory
                WHERE job_id=? AND item_id=? AND attempt_number=? AND repair_code=?''',
                (job_id, item['item_id'], item['attempts'], 'storage_schema_migrated')).fetchone()
            if prior and item['status'] == 'queued':
                continue
            current = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?'+lock,
                                   (evaluation_id,)).fetchone()
            if (item['status'] != 'failed' or item['error'] != 'OperationalError'
                    or not 0 < item['attempts'] < 2 or item['result_grading_sha256']
                    or current is None or manual(dict(current))
                    or current['calibration_program'] in excluded
                    or digest(current['grading_json']) != item['expected_grading_sha256']
                    or evaluation_fingerprint(current) != item['expected_evaluation_sha256']):
                raise ValueError('Storage repair is not eligible; original decision, scope or retry ceiling changed')
            source_hash = _source_fingerprint(conn, current['call_group_id'], lock=True)
            if source_hash != item['expected_source_sha256']:
                raise ValueError('Storage repair source changed')
            if conn.execute('SELECT history_id FROM EvaluationGradeHistory WHERE regrade_job_id=? AND evaluation_id=?',
                            (job_id, evaluation_id)).fetchone():
                raise ValueError('A published replacement exists; storage repair cannot replay it')
            conn.execute('''INSERT INTO RegradeRepairHistory(job_id,item_id,evaluation_id,attempt_number,
                repair_code,original_error_code,evaluation_sha256,source_sha256,repair_evidence_json,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)''', (job_id, item['item_id'], evaluation_id, item['attempts'],
                'storage_schema_migrated', item['error'], evaluation_fingerprint(current), source_hash,
                json.dumps({'confirmed_missing_before': evidence, 'schema_missing_after': []}), utc_now()))
            conn.execute("UPDATE RegradeItems SET status='queued',error=NULL,completed_at=NULL,next_attempt_at=NULL,updated_at=? WHERE item_id=?",
                         (utc_now(), item['item_id']))
            repaired += 1
        conn.execute("UPDATE RegradeJobs SET status='paused',completed_at=NULL,updated_at=? WHERE job_id=?",
                     (utc_now(), job_id))
        conn.commit()
        return {'job_id': job_id, 'requeued': repaired, 'status': 'paused'}
    except Exception:
        conn.rollback()
        raise


def rollback(conn, job_id):
    """Restore only this job's unchanged automatic evaluations; retain all history."""
    from db import utc_now
    from timestamp_regrade import _source_fingerprint
    if conn.backend != 'postgres':
        conn.execute('BEGIN IMMEDIATE')
    lock = ' FOR UPDATE' if conn.backend == 'postgres' else ''
    restored, skipped = 0, Counter()
    try:
        job = conn.execute('SELECT * FROM RegradeJobs WHERE job_id=?' + lock, (job_id,)).fetchone()
        if (not job or not job['grading_version'].startswith(VERSION+':')
                or job['status'] not in ('completed','stopped')):
            raise ValueError('Stop or complete the controlled job before rollback')
        items = conn.execute("SELECT * FROM RegradeItems WHERE job_id=? AND status IN ('completed','review_required') ORDER BY item_id", (job_id,)).fetchall()
        for item in items:
            saved = conn.execute('SELECT snapshot_json FROM EvaluationGradeHistory WHERE evaluation_id=? AND regrade_job_id=? ORDER BY history_id LIMIT 1', (item['evaluation_id'],job_id)).fetchone()
            if saved is None:
                skipped['history_missing'] += 1
                continue
            original = json.loads(saved['snapshot_json'])
            group = conn.execute('SELECT group_status,grading_token FROM CallGroups WHERE call_group_id=?'+lock, (original['call_group_id'],)).fetchone()
            current = conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=?'+lock, (item['evaluation_id'],)).fetchone()
            if current is None or manual(dict(current)):
                skipped['manual_or_missing'] += 1
                continue
            grade = json.loads(current['grading_json'] or '{}')
            if (not group or group['group_status'] in ('grading','accumulating') or group['grading_token']
                    or current['grading_version'] != job['grading_version']
                    or digest(current['grading_json']) != item['result_grading_sha256']
                    or (item['result_evaluation_sha256'] and evaluation_fingerprint(current) != item['result_evaluation_sha256'])
                    or _source_fingerprint(conn,original['call_group_id'],lock=True) != grade.get('recovery_source_sha256')):
                skipped['changed_since_recovery'] += 1
                continue
            columns = [k for k in current.keys() if k in original and k not in ('evaluation_id','call_uuid','call_group_id')]
            # Column names originate from the database schema, never user input.
            conn.execute('INSERT INTO EvaluationGradeHistory(evaluation_id,call_uuid,grading_version,snapshot_json,replaced_at,regrade_job_id) VALUES(?,?,?,?,?,?)',
                (current['evaluation_id'],current['call_uuid'],current['grading_version'],json.dumps(dict(current),default=str),utc_now(),job_id))
            conn.execute('UPDATE CallEvaluations SET '+','.join('"'+k+'"=?' for k in columns)+' WHERE evaluation_id=?',
                         tuple(original[k] for k in columns)+(current['evaluation_id'],))
            conn.execute("UPDATE RegradeItems SET status='rolled_back',updated_at=? WHERE item_id=?",(utc_now(),item['item_id']))
            restored += 1
        conn.commit()
        return {'restored':restored,'skipped':dict(skipped)}
    except Exception:
        conn.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    planning = commands.add_parser('plan')
    planning.add_argument('--baseline', required=True)
    planning.add_argument('--output', required=True)
    planning.add_argument('--max-calls', type=int, default=5)
    planning.add_argument('--exclude-program', action='append', default=[], choices=['DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA'])
    creation = commands.add_parser('create')
    creation.add_argument('--manifest', required=True)
    reporting = commands.add_parser('report')
    reporting.add_argument('--baseline', required=True)
    reporting.add_argument('--candidate', required=True)
    reporting.add_argument('--job', type=int, action='append', default=[])
    reporting.add_argument('--references', help='Private independent holdout decision JSON array')
    reporting.add_argument('--output', required=True)
    for command in ('run', 'status', 'pause', 'resume', 'stop', 'rollback'):
        sub = commands.add_parser(command)
        sub.add_argument('--job', type=int, required=True)
    args = parser.parse_args()
    if args.command == 'plan':
        result = plan(json.loads(Path(args.baseline).read_text(encoding='utf-8-sig')), max_calls=args.max_calls,
                      exclude_programs=args.exclude_program)
        with Path(args.output).open('x', encoding='utf-8') as output:
            json.dump(result, output, sort_keys=True)
        print(json.dumps({k:v for k,v in result.items() if k != 'calls'}))
        return
    from db import get_connection
    from timestamp_regrade import job_status, process_regrade_batch, set_job_status
    if args.command == 'report':
        conn = get_connection()
        try:
            if conn.backend == 'postgres':
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            else:
                conn.execute('PRAGMA query_only=ON')
            result = completion_report(conn,
                json.loads(Path(args.baseline).read_text(encoding='utf-8-sig')),
                json.loads(Path(args.candidate).read_text(encoding='utf-8-sig')), args.job,
                json.loads(Path(args.references).read_text(encoding='utf-8-sig')) if args.references else [])
            with Path(args.output).open('x', encoding='utf-8') as out:
                json.dump(result, out, sort_keys=True)
            print(json.dumps({k:v for k,v in result.items() if k not in ('comparison', 'remaining_exceptions')}))
        finally:
            conn.rollback()
            conn.close()
        return
    if args.command == 'create':
        conn = get_connection()
        try:
            job_id = create(conn, json.loads(Path(args.manifest).read_text(encoding='utf-8-sig')))
            print(json.dumps({'job_id': job_id, 'status': job_status(job_id)['status']}))
        finally:
            conn.close()
        return
    status = job_status(args.job)
    if not str(status.get('grading_version') or '').startswith(VERSION + ':'):
        raise ValueError('This command operates only controlled recovery jobs')
    if args.command == 'status':
        print(json.dumps(status))
    elif args.command == 'rollback':
        conn=get_connection()
        try:
            print(json.dumps(rollback(conn,args.job)))
        finally:
            conn.close()
    elif args.command in ('pause', 'resume', 'stop'):
        print(json.dumps(set_job_status(args.job, args.command)))
    else:
        # Run must be separately resumed; inspecting/creating a plan never starts work.
        try:
            while job_status(args.job)['status'] == 'running':
                stats = process_regrade_batch(1, job_id=args.job)
                print(json.dumps(stats), flush=True)
                if not stats['selected']:
                    time.sleep(5)
        except KeyboardInterrupt:
            set_job_status(args.job, 'pause')


if __name__ == '__main__':
    main()
