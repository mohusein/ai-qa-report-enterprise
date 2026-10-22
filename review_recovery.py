"""Plan and operate bounded recovery jobs. Planning never accesses a provider or writes a DB."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from review_backlog import VERSION, digest, manual


def plan(baseline, *, max_calls=5):
    if type(max_calls) is not int or not 1 <= max_calls <= 5000:
        raise ValueError('Choose 1..5000 calls; default canary is five')
    eligible, excluded = [], Counter()
    for c in baseline['cohort']:
        reason = ('manual' if c['manual'] else 'already_final' if c['state'] in ('PASS', 'FAIL', 'PARTIAL_PASS')
                  else 'non_gradable' if c['state'] in ('NON_GRADABLE', 'HANGUP')
                  else 'unsupported_program' if c['program'] not in ('DEBT', 'IDRDEBT', 'VA', 'MAGNOLIA')
                  else 'missing_transcript' if c['transcript_missing'] else None)
        if reason:
            excluded[reason] += 1
        else:
            eligible.append(c)
    # Deterministic stratification by program and reason; no outcome-based cherry-picking.
    eligible.sort(key=lambda c: c['call_token'])
    selected, strata = [], set()
    for c in eligible:
        key = (c['program'], tuple(c['reasons']))
        if key not in strata and len(selected) < max_calls:
            selected.append(c)
            strata.add(key)
    chosen = {c['call_token'] for c in selected}
    selected += [c for c in eligible if c['call_token'] not in chosen][:max_calls-len(selected)]
    result = {'version': VERSION, 'cohort_sha256': baseline['cohort_sha256'],
              'denominator': len(baseline['cohort']), 'eligible': len(eligible),
              'exclusions': dict(excluded), 'deferred': len(eligible)-len(selected),
              'calls': selected, 'max_attempts': 2, 'max_requests_per_attempt': 3,
              'max_units_per_attempt': 200000,
              'request_ceiling': len(selected)*6, 'unit_ceiling': len(selected)*400000,
              'concurrency': 1}
    result['manifest_sha256'] = digest(result)
    return result


def create(conn, manifest):
    """Explicit write step, initially paused. Reusing a manifest never duplicates work."""
    from db import utc_now
    check = dict(manifest)
    expected = check.pop('manifest_sha256')
    if digest(check) != expected or manifest['version'] != VERSION:
        raise ValueError('Invalid recovery manifest')
    calls = manifest['calls']
    if (not 0 <= len(calls) <= 5000 or len({c['evaluation_id'] for c in calls}) != len(calls)
            or manifest['max_attempts'] != 2 or manifest['max_requests_per_attempt'] != 3
            or manifest['max_units_per_attempt'] != 200000 or manifest['concurrency'] != 1):
        raise ValueError('Invalid recovery limits or duplicate calls')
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
            conn.execute('''INSERT INTO RegradeItems(job_id,evaluation_id,status,previous_grading_version,
                expected_grading_sha256,new_grading_version,updated_at) VALUES(?,?,?,?,?,?,?)''',
                (job, call['evaluation_id'], 'queued', row['grading_version'], call['grading_sha256'], version, now))
        conn.commit()
        return job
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
    creation = commands.add_parser('create')
    creation.add_argument('--manifest', required=True)
    for command in ('run', 'status', 'pause', 'resume', 'stop', 'rollback'):
        sub = commands.add_parser(command)
        sub.add_argument('--job', type=int, required=True)
    args = parser.parse_args()
    if args.command == 'plan':
        result = plan(json.loads(Path(args.baseline).read_text(encoding='utf-8-sig')), max_calls=args.max_calls)
        with Path(args.output).open('x', encoding='utf-8') as output:
            json.dump(result, output, sort_keys=True)
        print(json.dumps({k:v for k,v in result.items() if k != 'calls'}))
        return
    from db import get_connection
    from timestamp_regrade import job_status, process_regrade_batch, set_job_status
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
