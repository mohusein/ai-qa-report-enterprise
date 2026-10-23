import copy
import json
import os
from pathlib import Path
from urllib.parse import urlparse
from types import SimpleNamespace

import pytest

import db
import timestamp_regrade as jobs
from evidence_timestamps import validate_criterion_evidence
from grading_budget import Budget, BudgetExceeded, bounded_grading, budget_client
from review_backlog import snapshot, compare, digest, validation_metrics
from review_recovery import plan, create, rollback, completion_report


def successful_replacement():
    from calibration_profiles import PROFILES
    return dict(program='VA', score=90, overall_status='PASS', rubric_version=PROFILES['VA'].version,
                criteria=[dict(criterion_id=c.criterion_id, status='pass', evidence_verified=True)
                          for c in PROFILES['VA'].criteria])


def row(n=1, **changes):
    value = dict(evaluation_id=n, call_group_id=f'g{n}', call_uuid=f'g{n}',
                grading_json=json.dumps({'criteria': [{'criterion_id': 'VA_RECORDED_LINE',
                    'status': 'review_required', 'rationale': 'Evidence excerpt mismatch'}]}),
                overall_status='REVIEW_REQUIRED', calibration_program='VA',
                rubric_version='VA-2025-12-01-v1',
                transcription_text='a complete source conversation')
    value.update(changes)
    return value


def test_fixed_cohort_reconciliation_redacts_private_data_and_counts_overlap_once():
    first = row()
    first['grading_json'] = json.dumps({'criteria': [
        {'criterion_id': 'A', 'status': 'review_required', 'rationale': 'speaker unresolved PRIVATE CUSTOMER'},
        {'criterion_id': 'B', 'status': 'review_required', 'rationale': 'speaker unresolved PRIVATE CUSTOMER'},
        {'criterion_id': 'C', 'status': 'review_required', 'rationale': 'excerpt mismatch'}]})
    baseline = snapshot([first, row(2, decision_source='manual')])
    assert 'PRIVATE CUSTOMER' not in json.dumps(baseline)
    reasons = baseline['summary']['dimensions']['reason']
    assert {r['key']:r['calls'] for r in reasons} == {'speaker_unresolved': 1, 'excerpt_mismatch': 1}
    assert baseline['summary']['states'] == {'REVIEW_REQUIRED': 1, 'MANUAL': 1}
    assert compare(baseline, baseline)['newly_final'] == 0
    with pytest.raises(ValueError, match='Cohort changed'):
        compare(baseline, snapshot([first]))
    with pytest.raises(ValueError, match='unique'):
        snapshot([first, first])


def test_plan_fixed_denominator_exclusions_and_repeatability():
    records = [row(i) for i in range(1, 15)]
    records[0]['decision_source'] = 'manual'
    records[1]['overall_status'] = 'NON_GRADABLE'
    records[2]['calibration_program'] = 'UNKNOWN'
    records[3]['transcription_text'] = ''
    baseline = snapshot(records)
    manifest = plan(baseline)
    assert manifest == plan(baseline)
    assert manifest['denominator'] == 14
    assert manifest['eligible'] == 10 and len(manifest['calls']) == 5
    assert manifest['request_ceiling'] == 30 and manifest['concurrency'] == 1
    assert len(manifest['exclusions']) == 4


def test_audit_counts_explicit_semantic_and_validation_codes_separately():
    value=row()
    value['grading_json']=json.dumps({'criteria':[
        dict(criterion_id='A',status='review_required',evidence_validation_code='excerpt_mismatch',
             semantic_validation={'reason_code':'incorrect_rule_application'}),
        dict(criterion_id='B',status='review_required',evidence_validation_warning='unknown_speaker_role')
    ]})
    summary=snapshot([value])['summary']['dimensions']
    assert summary['semantic']==[{'key':('VA','incorrect_rule_application'),'calls':1}]
    assert {tuple(v['key']):v['calls'] for v in summary['validation']}=={
        ('VA','excerpt_mismatch'):1,('VA','unknown_speaker_role'):1}


def test_invalid_stored_schema_remains_a_visible_processing_exception():
    value=row();value['grading_json']=json.dumps({'criteria':{'private':'invalid legacy array'}})
    result=snapshot([value])
    assert result['cohort'][0]['stage']=='processing_recovery'
    assert result['summary']['automatic_final']==0
    assert 'invalid legacy array' not in json.dumps(result)


def test_accuracy_counts_only_independent_holdout_predictions_with_uncertainty():
    candidate=snapshot([row(1),row(2),row(3)])
    for call in candidate['cohort']:
        call['state']='PASS'
    refs=[dict(call_token=c['call_token'],decision='FAIL',reference_source='independently_adjudicated',split='holdout',critical_failure=True)
          for c in candidate['cohort']]
    refs[1]['split']='tuning'
    result=validation_metrics(candidate,refs)
    assert result['counts']['predictions']==2
    assert result['false_pass_rate']==1 and result['critical_errors']==2
    assert result['agreement_95pct_wilson'][1] > 0  # zero agreement in n=2 isn't population certainty
    assert validation_metrics(candidate,[])['agreement'] is None


def test_segment_binding_repairs_duplicate_quotes_without_changing_provenance():
    segments = [dict(start=1, end=2, text='This call is being recorded', speaker='Agent', recording_id='r1'),
                dict(start=5, end=7, text='This call is being recorded', speaker='Unknown', recording_id='r2')]
    item = dict(status='pass', evidence=[dict(excerpt=segments[1]['text'])])
    assert validate_criterion_evidence(item, segments, 10)[1] == 'excerpt_mismatch'
    item['evidence'][0]['segment_index'] = 1
    validated, error = validate_criterion_evidence(item, segments, 10)
    assert error is None
    assert validated['evidence'][0]['recording_id'] == 'r2'
    assert validated['evidence'][0]['speaker_role'] == 'unknown'
    assert validated['evidence'][0]['start_seconds'] == 5
    assert validated['evidence'][0]['segment_index'] == 1


def test_nullable_schema_indexes_do_not_activate_reviewed_reply_matching():
    item=dict(status='pass',evidence=[dict(excerpt='This call is being recorded',segment_index=0,
        turn_index=None,question_turn_index=None,question_excerpt=None)])
    value,error=validate_criterion_evidence(item,[dict(start=0,end=3,text='This call is being recorded')],5)
    assert error is None and value['evidence'][0]['segment_index']==0


@pytest.mark.parametrize('index,excerpt', [(True, 'The call is recorded'), (99, 'The call is recorded'),
                                          (0, 'words that were invented'), (0, 'yes')])
def test_segment_binding_rejects_invented_invalid_or_ambiguous_brief_evidence(index, excerpt):
    result, error = validate_criterion_evidence(dict(status='pass', evidence=[dict(segment_index=index, excerpt=excerpt)]),
                                               [dict(start=0, end=2, text='The call is recorded yes')], 3)
    assert error and result['status'] == 'review_required'
    assert result['evidence_validation_code'] == error


def test_provider_budget_counts_failed_requests_and_disables_hidden_retries(monkeypatch):
    import config
    monkeypatch.setattr(config, 'QA_PROVIDER', 'openai')
    calls, settings = [], []
    def request(**kwargs):
        calls.append(kwargs)
        raise TimeoutError('private provider text')
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=request)))
    client.with_options = lambda **kwargs: (settings.append(kwargs) or client)
    budget = Budget(max_requests=1)
    with bounded_grading(budget):
        bounded = budget_client(client)
        with pytest.raises(TimeoutError):
            bounded.chat.completions.create(messages=[{'role':'user','content':'test'}])
        with pytest.raises(BudgetExceeded):
            bounded.chat.completions.create(messages=[])
    assert budget.requests == 1 and len(calls) == 1
    assert settings == [{'timeout':120, 'max_retries':0}]
    assert calls[0]['max_completion_tokens'] == 4096
    assert budget_client(client) is client


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    postgres = os.getenv('QA_RECOVERY_POSTGRES_URL', '')
    if postgres:
        url = urlparse(postgres)
        assert url.hostname in ('127.0.0.1', 'localhost', 'qa-review-recovery-postgres')
        assert url.path == '/qa_recovery_test', 'Use only the disposable recovery test database'
        monkeypatch.setenv('DATABASE_URL', postgres)
        monkeypatch.setattr(db.config, 'DATABASE_URL', postgres)
    monkeypatch.setattr(db, 'DB_PATH', tmp_path/'recovery.db')
    db.init_db()
    conn = db.get_connection()
    if postgres:
        conn.execute('TRUNCATE RegradeAttemptHistory,RegradeRepairHistory,RegradeItems,RegradeJobs,EvaluationGradeHistory,EvaluationReviews,CallEvaluations,CallGroupRecordings,CallGroups,IngestedRecordings,RegradeClaims RESTART IDENTITY CASCADE')
        conn.commit()
    now = db.utc_now()
    for n in range(1, 4):
        group = f'g{n}'
        conn.execute('''INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
            latest_segment_received_at,group_status,ready_after,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)''', (group,'test','test','test',now,'completed',now,now,now))
        conn.execute('''INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,
            remote_size,remote_modified_at,status,raw_disposition,discovered_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)''', ('test',group,group,group,1,1,'completed','XFER',now,now))
        db.save_evaluation(conn, group, {'call_group_id':group}, 'a complete source conversation',
                           {'program':'VA','rubric_version':'VA-2025-12-01-v1',
                            'review_required':True,'criteria':[dict(criterion_id='A',status='review_required')]})
    conn.commit()
    def combined(conn, group):
        return ('a complete source conversation', [], {'call_group_id':group,
                'source_program':'VA',
                'timestamp_segments':[dict(start=0,end=10,text='a complete source conversation',speaker_role_reviewed=True)],
                'audio_duration_seconds':10, 'transcript_status':'completed'})
    monkeypatch.setattr(jobs, 'combined_group_transcript', combined)
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: successful_replacement())
    yield conn
    conn.close()


def manifest_for(conn, limit=3):
    return plan(snapshot([dict(r) for r in conn.execute('SELECT * FROM CallEvaluations').fetchall()]), max_calls=limit)


def test_job_creation_idempotency_dry_start_history_and_safe_replay(seeded):
    manifest = manifest_for(seeded)
    job = create(seeded, manifest)
    assert create(seeded, manifest) == job
    assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    jobs.set_job_status(job, 'resume')
    for _ in range(3):
        assert jobs.process_regrade_batch(limit=100, job_id=job)['selected'] == 1
    assert jobs.job_status(job)['counts'] == {'completed':3}
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 3
    assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    assert create(seeded, manifest) == job
    assert seeded.execute('SELECT COUNT(*) FROM CallEvaluations').fetchone()[0] == 3


def test_cancel_preserves_saved_result_and_prevents_queued_work(seeded):
    job = create(seeded, manifest_for(seeded))
    jobs.set_job_status(job, 'resume')
    jobs.process_regrade_batch(job_id=job)
    jobs.set_job_status(job, 'stop')
    assert jobs.job_status(job)['counts'] == {'completed':1, 'cancelled':2}
    assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    with pytest.raises(ValueError, match='Stopped'):
        jobs.set_job_status(job, 'resume')


def test_manual_or_source_change_after_selection_skips_without_model(seeded, monkeypatch):
    job = create(seeded, manifest_for(seeded))
    ids = [r[0] for r in seeded.execute('SELECT evaluation_id FROM RegradeItems WHERE job_id=? ORDER BY item_id',(job,)).fetchall()]
    seeded.execute("UPDATE CallEvaluations SET decision_source='manual',reviewed=1,qa_score=77,overall_status='PASS' WHERE evaluation_id=?", (ids[0],))
    seeded.execute("UPDATE CallEvaluations SET grading_json='{}' WHERE evaluation_id=?", (ids[1],))
    seeded.commit()
    monkeypatch.setattr(jobs,'evaluate_routed_call',lambda *args: pytest.fail('Provider should not run'))
    jobs.set_job_status(job,'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1
    assert seeded.execute('SELECT qa_score FROM CallEvaluations WHERE evaluation_id=?',(ids[0],)).fetchone()[0] == 77


def test_manual_edit_during_provider_call_wins_and_no_history_is_written(seeded, monkeypatch):
    job = create(seeded,manifest_for(seeded, 1))
    def evaluate(*args):
        conn=db.get_connection()
        conn.execute("UPDATE CallEvaluations SET decision_source='manual',reviewed=1,qa_score=71,overall_status='PASS'")
        conn.commit();conn.close()
        return successful_replacement()
    monkeypatch.setattr(jobs,'evaluate_routed_call',evaluate)
    jobs.set_job_status(job,'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 0
    assert seeded.execute('SELECT qa_score FROM CallEvaluations LIMIT 1').fetchone()[0] == 71


def test_technical_retry_is_bounded_delayed_and_does_not_change_grade(seeded, monkeypatch):
    job=create(seeded,manifest_for(seeded,1))
    before=seeded.execute('SELECT grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()
    monkeypatch.setattr(jobs,'evaluate_routed_call',lambda *args: (_ for _ in ()).throw(TimeoutError('private')))
    jobs.set_job_status(job,'resume')
    assert jobs.process_regrade_batch(job_id=job)['retryable_error'] == 1
    assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    seeded.execute("UPDATE RegradeItems SET updated_at='2000-01-01T00:00:00+00:00',next_attempt_at='2000-01-01T00:00:00+00:00' WHERE job_id=?",(job,));seeded.commit()
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    assert 'private' not in json.dumps(jobs.job_status(job))
    assert [r[0] for r in before] == [r[0] for r in seeded.execute('SELECT grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()]


def test_manifest_drift_or_concurrent_manual_review_rolls_back_creation(seeded):
    manifest=manifest_for(seeded)
    seeded.execute("UPDATE CallEvaluations SET reviewed=1");seeded.commit()
    with pytest.raises(ValueError,match='Baseline changed'):
        create(seeded,manifest)
    assert seeded.execute('SELECT COUNT(*) FROM RegradeJobs').fetchone()[0] == 0


def test_trusted_turn_provenance_survives_grouping_and_legacy_regrade(seeded, monkeypatch):
    import regrade_reports as legacy
    from ingestion.call_grouping import combined_group_transcript
    source=[dict(start=0,end=3,text='This call is being recorded',speaker_role='agent',
                 speaker_id='a',speaker_role_reviewed=True)]
    recording=seeded.execute("SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id='g1'").fetchone()[0]
    seeded.execute('''UPDATE IngestedRecordings SET transcription_text=?,transcription_status='completed',
        transcription_segments_json=?,metadata_json=? WHERE ingestion_id=?''',
        (source[0]['text'],json.dumps(source),json.dumps(dict(audio_duration_seconds=10,
            transcript_complete=True,recording_incomplete=False)),recording))
    seeded.execute('INSERT INTO CallGroupRecordings VALUES(?,?,1,?)',('g1',recording,db.utc_now()))
    seeded.commit()
    _,_,metadata=combined_group_transcript(seeded,'g1')
    assert metadata['timestamp_segments'][0]['speaker_role_reviewed'] is True
    calls=[]
    def evaluate(engine, transcript, metadata):
        assert metadata['timestamp_segments'][0]['speaker_role_reviewed'] is True
        metadata['selected_calibration']='VA'
        calls.append(1)
        return dict(program='VA',score=90,overall_status='PASS')
    monkeypatch.setattr(legacy,'evaluate_routed_call',evaluate)
    first=seeded.execute("SELECT evaluation_id FROM CallEvaluations WHERE call_group_id='g1'").fetchone()[0]
    seeded.commit()  # PostgreSQL test reads must not block startup DDL in another connection.
    assert legacy.regrade_reports(evaluation_id=first)['completed']==1
    assert calls==[1]


def test_recording_evidence_edit_during_grading_prevents_stale_publication(seeded, monkeypatch):
    recording=seeded.execute("SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id='g1'").fetchone()[0]
    seeded.execute('INSERT INTO CallGroupRecordings VALUES(?,?,1,?)',('g1',recording,db.utc_now()))
    seeded.commit()
    job=create(seeded,manifest_for(seeded,3))
    target=seeded.execute('SELECT e.call_group_id FROM RegradeItems i JOIN CallEvaluations e ON e.evaluation_id=i.evaluation_id WHERE i.job_id=? ORDER BY i.item_id LIMIT 1',(job,)).fetchone()[0]
    rec=seeded.execute('SELECT ingestion_id FROM IngestedRecordings WHERE call_group_id=?',(target,)).fetchone()[0]
    if target!='g1':
        seeded.execute('INSERT INTO CallGroupRecordings VALUES(?,?,1,?)',(target,rec,db.utc_now()));seeded.commit()
    def evaluate(*args):
        conn=db.get_connection()
        conn.execute('UPDATE IngestedRecordings SET transcription_segments_json=? WHERE ingestion_id=?',
                     (json.dumps([dict(start=0,end=2,text='updated reviewed source')]),rec))
        conn.commit();conn.close()
        return successful_replacement()
    monkeypatch.setattr(jobs,'evaluate_routed_call',evaluate)
    jobs.set_job_status(job,'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped']==1
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0]==0


def test_two_consumers_cannot_exceed_controlled_job_concurrency(seeded, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    entered,release=threading.Event(),threading.Event()
    def evaluate(*args):
        entered.set()
        assert release.wait(10)
        return successful_replacement()
    monkeypatch.setattr(jobs,'evaluate_routed_call',evaluate)
    job=create(seeded,manifest_for(seeded))
    jobs.set_job_status(job,'resume')
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(jobs.process_regrade_batch,1,job_id=job)
        try:
            assert entered.wait(10)
            assert pool.submit(jobs.process_regrade_batch,1,job_id=job).result(10)['selected']==0
        finally:
            release.set()
        assert first.result(10)['completed']==1


def test_crashed_item_recovers_once_under_new_lease(seeded):
    job=create(seeded,manifest_for(seeded,1))
    seeded.execute("UPDATE RegradeItems SET status='processing',lease_token='expired',updated_at='2000-01-01',attempts=1 WHERE job_id=?",(job,));seeded.commit()
    jobs.set_job_status(job,'resume')
    assert jobs.process_regrade_batch(job_id=job)['completed']==1
    row=seeded.execute('SELECT lease_token,attempts FROM RegradeItems WHERE job_id=?',(job,)).fetchone()
    assert row['lease_token']!='expired' and row['attempts']==2
    assert jobs.process_regrade_batch(job_id=job)['selected']==0


def test_selective_rollback_is_idempotent_and_preserves_manual_updates(seeded):
    original={r['evaluation_id']:dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()}
    job=create(seeded,manifest_for(seeded))
    jobs.set_job_status(job,'resume')
    for _ in range(3):
        assert jobs.process_regrade_batch(job_id=job)['completed']==1
    manual_id=min(original)
    seeded.execute("UPDATE CallEvaluations SET decision_source='manual',reviewed=1,qa_score=72 WHERE evaluation_id=?",(manual_id,));seeded.commit()
    result=rollback(seeded,job)
    assert result=={'restored':2,'skipped':{'manual_or_missing':1}}
    for row in seeded.execute('SELECT * FROM CallEvaluations').fetchall():
        if row['evaluation_id']!=manual_id:
            assert dict(row)==original[row['evaluation_id']]
        else:
            assert row['qa_score']==72 and row['decision_source']=='manual'
    assert rollback(seeded,job)['restored']==0
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0]==5


@pytest.mark.parametrize('field,value', [('request_ceiling', 99999), ('unit_ceiling', 1),
                                       ('denominator', 99), ('deferred', -1), ('concurrency', True)])
def test_rehashed_manifest_cannot_change_execution_scope_or_limits(seeded, field, value):
    manifest = manifest_for(seeded)
    manifest[field] = value
    manifest['manifest_sha256'] = digest({k:v for k,v in manifest.items() if k != 'manifest_sha256'})
    with pytest.raises(ValueError, match='Invalid recovery limits'):
        create(seeded, manifest)
    assert seeded.execute('SELECT COUNT(*) FROM RegradeJobs').fetchone()[0] == 0


def test_duplicate_frozen_cohort_is_rejected_instead_of_collapsing_population():
    baseline = snapshot([row()])
    baseline['cohort'].append(copy.deepcopy(baseline['cohort'][0]))
    with pytest.raises(ValueError, match='duplicate fixed cohort'):
        plan(baseline)
    with pytest.raises(ValueError, match='duplicate fixed cohort'):
        compare(baseline, baseline)


def test_saved_semantic_codes_classify_without_relying_on_private_reason_text():
    value = row()
    value['grading_json'] = json.dumps({'criteria': [dict(criterion_id='A', status='review_required',
        semantic_validation={'reason_code':'incorrect_rule_application'})]})
    assert snapshot([value])['cohort'][0]['reasons'] == ['rule_interpretation']


def test_source_edit_after_plan_is_skipped_before_provider_request(seeded, monkeypatch):
    job = create(seeded, manifest_for(seeded, 1))
    seeded.execute("UPDATE IngestedRecordings SET metadata_json=?", (json.dumps({'source_program':'DEBT'}),))
    seeded.commit()
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: pytest.fail('Changed source must not be graded'))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1
    assert seeded.execute('SELECT error FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0] == 'source_changed_since_plan'


def test_saved_routing_edit_after_plan_is_skipped_before_provider_request(seeded, monkeypatch):
    job = create(seeded, manifest_for(seeded, 1))
    seeded.execute("UPDATE CallEvaluations SET rubric_version='changed-approved-rules'")
    seeded.commit()
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: pytest.fail('Changed rule version must not be graded'))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1


def test_failed_attempts_have_transactional_redacted_immutable_usage_history(seeded, monkeypatch):
    job = create(seeded, manifest_for(seeded, 1))
    def fail(*args):
        from grading_budget import _current
        _current.get().requests += 1
        raise TimeoutError('PRIVATE CALL DETAILS')
    monkeypatch.setattr(jobs, 'evaluate_routed_call', fail)
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['retryable_error'] == 1
    first = dict(seeded.execute('SELECT * FROM RegradeAttemptHistory').fetchone())
    assert first['outcome'] == 'retryable_error' and first['error_code'] == 'provider_timeout'
    assert json.loads(first['budget_usage_json'])['requests'] == 1
    assert 'PRIVATE' not in json.dumps(first)
    seeded.execute("UPDATE RegradeItems SET next_attempt_at='2000-01-01'")
    seeded.commit()
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    attempts = seeded.execute('SELECT * FROM RegradeAttemptHistory ORDER BY attempt_id').fetchall()
    assert len(attempts) == 2 and dict(attempts[0]) == first
    assert json.loads(attempts[1]['budget_usage_json'])['requests'] == 1
    with pytest.raises(ValueError, match='bounded'):
        jobs.set_job_status(job, 'retry_failed')


@pytest.mark.parametrize('replacement', [dict(overall_status='PASS', score=None),
    dict(overall_status='PASS', score=float('nan')), dict(overall_status='INVALID', score=100),
    dict(overall_status='PASS', score=90, criteria=[dict(status='review_required')])])
def test_malformed_or_unresolved_final_result_preserves_original_grade(seeded, monkeypatch, replacement):
    original = [r[0] for r in seeded.execute('SELECT grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()]
    job = create(seeded, manifest_for(seeded, 1))
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: replacement)
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 0
    assert original == [r[0] for r in seeded.execute('SELECT grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()]


def test_completion_report_keeps_exact_exceptions_and_requires_real_accuracy(seeded):
    baseline = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    job = create(seeded, plan(baseline, max_calls=1))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['completed'] == 1
    candidate = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    report = completion_report(seeded, baseline, candidate, [job])
    assert report['comparison']['denominator'] == 3
    assert report['regraded_unique_calls'] == 1 and report['remaining_exception_count'] == 2
    assert report['attempts'] == 1 and report['calls_per_active_minute'] > 0
    assert report['acceptance']['blockers'] == ['independent_holdout_accuracy_unmeasured',
                                               'pilot_final_decisions_not_independently_reviewed']
    final_call = next(c for c in candidate['cohort'] if c['state'] == 'PASS')
    reference = dict(call_token=final_call['call_token'], decision='PASS', split='holdout',
                     reference_source='independently_adjudicated')
    assert completion_report(seeded, baseline, candidate, [job], [reference])['acceptance']['passed'] is True


def test_unavailable_historical_rules_are_exact_plan_exceptions():
    result = plan(snapshot([row(1, rubric_version='old-policy'), row(2, rubric_version=None), row(3)]))
    assert result['eligible'] == 1 and result['exclusions'] == {'rule_version_unavailable': 2}


def test_execution_rechecks_approved_profile_version_before_spending(seeded, monkeypatch):
    from calibration_profiles import PROFILES
    from dataclasses import replace
    job = create(seeded, manifest_for(seeded, 1))
    monkeypatch.setitem(PROFILES, 'VA', replace(PROFILES['VA'], version='new-approved-version'))
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: pytest.fail('Rule drift cannot make paid requests'))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['skipped'] == 1
    assert seeded.execute('SELECT error FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0] == 'rule_version_unavailable'


def test_quota_exhaustion_pauses_other_work_without_erasing_original_results(seeded, monkeypatch):
    from provider_reliability import ProviderQuotaBlocked
    job = create(seeded, manifest_for(seeded))
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: (_ for _ in ()).throw(ProviderQuotaBlocked('PRIVATE')))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    status = jobs.job_status(job)
    assert status['status'] == 'paused' and status['counts'] == {'failed': 1, 'queued': 2}
    assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 0


def test_rollback_preserves_later_scalar_decision_edits(seeded):
    job = create(seeded, manifest_for(seeded, 1))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['completed'] == 1
    item = seeded.execute('SELECT evaluation_id FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0]
    seeded.execute('UPDATE CallEvaluations SET qa_score=45 WHERE evaluation_id=?', (item,))
    seeded.commit()
    assert rollback(seeded, job) == {'restored': 0, 'skipped': {'changed_since_recovery': 1}}
    assert seeded.execute('SELECT qa_score FROM CallEvaluations WHERE evaluation_id=?', (item,)).fetchone()[0] == 45


def test_single_holdout_label_cannot_accept_multiple_pilot_final_decisions(seeded):
    baseline = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    job = create(seeded, plan(baseline, max_calls=3))
    jobs.set_job_status(job, 'resume')
    for _ in range(3):
        assert jobs.process_regrade_batch(job_id=job)['completed'] == 1
    candidate = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    ref = dict(call_token=candidate['cohort'][0]['call_token'], decision='PASS', split='holdout',
               reference_source='independently_adjudicated')
    report = completion_report(seeded, baseline, candidate, [job], [ref])
    assert report['acceptance']['passed'] is False
    assert report['acceptance']['blockers'] == ['pilot_final_decisions_not_independently_reviewed']
    assert report['acceptance']['pilot_final_decisions_requiring_review'] == 3


def test_pipeline_capture_separates_transfers_from_other_evaluations(seeded):
    from review_backlog import capture
    seeded.execute("UPDATE IngestedRecordings SET raw_disposition='SALE' WHERE call_group_id='g3'")
    seeded.commit()
    report = capture(seeded)
    assert report['summary']['unique_calls'] == 2
    assert report['pipeline_evaluations']['unique_calls'] == 3
    assert report['pipeline_reconciliation']['evaluations_outside_transfer_population'] == 1
    assert report['pipeline_reconciliation']['recording_rows'] == 3
    assert all(c['source_sha256'] for c in report['cohort'])


def test_disagreeing_saved_rule_versions_never_enter_paid_plan():
    value = row()
    grade = json.loads(value['grading_json'])
    grade['rubric_version'] = 'different-approved-version'
    value['grading_json'] = json.dumps(grade)
    baseline = snapshot([value])
    assert baseline['cohort'][0]['rule_version_consistent'] is False
    assert plan(baseline)['exclusions'] == {'rule_version_unavailable': 1}


def test_criterion_coverage_required_even_for_finite_final_result(seeded, monkeypatch):
    job = create(seeded, manifest_for(seeded, 1))
    replacement = successful_replacement()
    replacement['criteria'].pop()
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: replacement)
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    assert seeded.execute('SELECT error FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0] == 'incomplete_criterion_coverage'
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 0


@pytest.mark.parametrize('column,value', [('segment_number', 2), ('local_path', '/changed/audio.wav'),
                                        ('call_ended_at', '2026-10-23T15:00:00Z'),
                                        ('transcription_model', 'changed-model')])
def test_every_consumed_recording_input_is_bound_in_source_fingerprint(seeded, column, value):
    from timestamp_regrade import _source_fingerprint
    before = _source_fingerprint(seeded, 'g1')
    seeded.execute(f'UPDATE IngestedRecordings SET {column}=? WHERE call_group_id=?', (value, 'g1'))
    seeded.commit()
    assert _source_fingerprint(seeded, 'g1') != before


def test_other_operator_final_decisions_cannot_accept_a_skipped_pilot(seeded):
    baseline = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    job = create(seeded, plan(baseline, max_calls=1))
    selected_id = seeded.execute('SELECT evaluation_id FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0]
    other = seeded.execute('SELECT * FROM CallEvaluations WHERE evaluation_id<>? LIMIT 1', (selected_id,)).fetchone()
    seeded.execute("UPDATE RegradeItems SET status='skipped',error='source_changed' WHERE job_id=?", (job,))
    db.save_evaluation(seeded, other['call_uuid'], {'call_group_id': other['call_group_id']},
                       other['transcription_text'], successful_replacement())
    seeded.commit()
    candidate = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    other_call = next(c for c in candidate['cohort'] if c['evaluation_id'] == other['evaluation_id'])
    ref = dict(call_token=other_call['call_token'], decision='PASS', split='holdout',
               reference_source='independently_adjudicated')
    report = completion_report(seeded, baseline, candidate, [job], [ref])
    assert report['comparison']['newly_final'] == 1
    assert report['attributable_published_unique_calls'] == 0
    assert report['accuracy']['counts'].get('predictions', 0) == 0
    assert report['acceptance']['passed'] is False
    assert 'no_job_attributable_new_final_decisions' in report['acceptance']['blockers']


def test_later_edits_cannot_be_used_as_pilot_accuracy_evidence(seeded):
    baseline = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    job = create(seeded, plan(baseline, max_calls=1))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['completed'] == 1
    seeded.execute('UPDATE CallEvaluations SET qa_score=45')
    seeded.commit()
    candidate = snapshot([dict(r) for r in seeded.execute('SELECT * FROM CallEvaluations').fetchall()])
    report = completion_report(seeded, baseline, candidate, [job])
    assert report['attributable_published_unique_calls'] == 0
    assert 'published_results_changed_or_unverifiable' in report['acceptance']['blockers']


@pytest.mark.parametrize('status', ['NON_GRADABLE', 'HANGUP', 'REVIEW_REQUIRED'])
def test_terminal_results_retain_verified_profile_with_explicit_provenance(seeded, monkeypatch, status):
    from program_calibration import _terminal_result
    job = create(seeded, manifest_for(seeded, 1))
    call_type = {'NON_GRADABLE': 'VOICEMAIL', 'HANGUP': 'CUSTOMER_HANGUP',
                 'REVIEW_REQUIRED': 'TECHNICAL_FAILURE'}[status]
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args:
                        _terminal_result('VA', call_type, status, 'Source supported terminal classification'))
    jobs.set_job_status(job, 'resume')
    result = jobs.process_regrade_batch(job_id=job)
    assert result['review_required' if status == 'REVIEW_REQUIRED' else 'completed'] == 1
    item = seeded.execute('SELECT evaluation_id FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0]
    grade = json.loads(seeded.execute('SELECT grading_json FROM CallEvaluations WHERE evaluation_id=?', (item,)).fetchone()[0])
    assert grade['rubric_version'] == 'VA-2025-12-01-v1'
    assert grade['recovery_rule_version_source'] == 'preflight_verified_profile_for_terminal_result'
    assert grade['score'] is None and grade['overall_status'] == status


def test_pilot_covers_programs_before_filling_reason_strata():
    from calibration_profiles import PROFILES
    baseline = snapshot([row(i) for i in range(1, 13)])
    for i, call in enumerate(baseline['cohort']):
        call['reasons'] = [f'valid-distinct-reason-{i}']
    for call, program in zip(baseline['cohort'][-2:], ['DEBT', 'IDRDEBT']):
        call['program'] = program
        call['rubric_version'] = PROFILES[program].version
    manifest = plan(baseline, max_calls=5)
    assert {c['program'] for c in manifest['calls']} == {'VA', 'DEBT', 'IDRDEBT'}
    assert len(manifest['calls']) == 5 and manifest['request_ceiling'] == 30
    assert manifest == plan(baseline, max_calls=5)


@pytest.mark.parametrize('block', ['cooldown', 'quota'])
def test_provider_preflight_does_not_consume_unsent_item_attempts(seeded, monkeypatch, block):
    import provider_reliability as provider
    job = create(seeded, manifest_for(seeded))
    jobs.set_job_status(job, 'resume')
    error = provider.ProviderCooldown(180) if block == 'cooldown' else provider.ProviderQuotaBlocked('blocked')
    monkeypatch.setattr(provider, 'provider_preflight', lambda *args: (_ for _ in ()).throw(error))
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: pytest.fail('Preflight cannot spend requests'))
    for _ in range(3):
        assert jobs.process_regrade_batch(job_id=job)['selected'] == 0
    items = seeded.execute('SELECT status,attempts FROM RegradeItems WHERE job_id=?', (job,)).fetchall()
    assert all(i['status'] == 'queued' and i['attempts'] == 0 for i in items)
    assert seeded.execute('SELECT COUNT(*) FROM RegradeAttemptHistory').fetchone()[0] == 0
    assert jobs.job_status(job)['status'] == ('running' if block == 'cooldown' else 'paused')


@pytest.mark.parametrize('migration_gap', ['result_evaluation_sha256', 'lease_token', 'attempt_history'])
def test_missing_recovery_storage_blocks_before_claim_or_provider(seeded, monkeypatch, migration_gap):
    job = create(seeded, manifest_for(seeded))
    jobs.set_job_status(job, 'resume')
    if migration_gap == 'attempt_history':
        seeded.execute('DROP TABLE RegradeAttemptHistory')
    else:
        seeded.execute('ALTER TABLE RegradeItems DROP COLUMN '+migration_gap)
    seeded.commit()
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: pytest.fail('Storage must be available before spending'))
    stats = jobs.process_regrade_batch(job_id=job)
    assert stats['selected'] == 0 and stats['blocked'] == 'schema_missing'
    assert any(migration_gap == 'attempt_history' or migration_gap in c for c in stats['missing_schema'])
    assert all(r['attempts'] == 0 and r['status'] == 'queued'
               for r in seeded.execute('SELECT attempts,status FROM RegradeItems WHERE job_id=?', (job,)).fetchall())
    assert jobs.job_status(job)['status'] == 'paused'
    assert seeded.execute('SELECT COUNT(*) FROM EvaluationGradeHistory').fetchone()[0] == 0


def test_excluded_program_stays_in_parent_denominator_but_never_in_manifest():
    from calibration_profiles import PROFILES
    baseline = snapshot([row(1), row(2, calibration_program='DEBT', rubric_version=PROFILES['DEBT'].version)])
    manifest = plan(baseline, exclude_programs=('va',))
    assert manifest['denominator'] == 2 and manifest['eligible'] == 1
    assert manifest['exclude_programs'] == ['VA'] and manifest['exclusions'] == {'excluded_program': 1}
    assert {c['program'] for c in manifest['calls']} == {'DEBT'}


def test_rehashed_manifest_cannot_select_a_program_explicitly_excluded(seeded):
    manifest = manifest_for(seeded)
    manifest['exclude_programs'] = ['VA']
    manifest['manifest_sha256'] = digest({k:v for k,v in manifest.items() if k != 'manifest_sha256'})
    with pytest.raises(ValueError, match='Ineligible'):
        create(seeded, manifest)
    assert seeded.execute('SELECT COUNT(*) FROM RegradeJobs').fetchone()[0] == 0


def test_explicit_storage_repair_retains_attempt_usage_and_immutable_failure_audit(seeded, monkeypatch):
    from review_recovery import repair_storage_failures
    import sqlite3
    job = create(seeded, manifest_for(seeded, 1))
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: (_ for _ in ()).throw(sqlite3.OperationalError('missing private schema')))
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['failed'] == 1
    item = dict(seeded.execute('SELECT * FROM RegradeItems WHERE job_id=?', (job,)).fetchone())
    audit = dict(seeded.execute('SELECT * FROM RegradeAttemptHistory').fetchone())
    kwargs = dict(confirmed_missing_columns=['RegradeItems.result_evaluation_sha256'])
    result = repair_storage_failures(seeded, job, [item['evaluation_id']], **kwargs)
    assert result == {'job_id': job, 'requeued': 1, 'status': 'paused'}
    repaired = dict(seeded.execute('SELECT * FROM RegradeItems WHERE job_id=?', (job,)).fetchone())
    assert repaired['attempts'] == 1 and repaired['budget_usage_json'] == item['budget_usage_json']
    assert dict(seeded.execute('SELECT * FROM RegradeAttemptHistory').fetchone()) == audit
    assert repair_storage_failures(seeded, job, [item['evaluation_id']], **kwargs)['requeued'] == 0
    assert seeded.execute('SELECT COUNT(*) FROM RegradeRepairHistory').fetchone()[0] == 1
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: successful_replacement())
    jobs.set_job_status(job, 'resume')
    assert jobs.process_regrade_batch(job_id=job)['completed'] == 1
    assert seeded.execute('SELECT attempts FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0] == 2


@pytest.mark.parametrize('obstacle', ['manual', 'changed_source', 'exhausted', 'excluded_program'])
def test_storage_repair_cannot_bypass_scope_or_decision_guards(seeded, obstacle):
    from review_recovery import repair_storage_failures
    job = create(seeded, manifest_for(seeded, 1))
    seeded.execute("UPDATE RegradeItems SET status='failed',error='OperationalError',attempts=? WHERE job_id=?",
                   (2 if obstacle == 'exhausted' else 1, job))
    if obstacle == 'manual':
        seeded.execute('UPDATE CallEvaluations SET reviewed=1')
    if obstacle == 'changed_source':
        seeded.execute("UPDATE IngestedRecordings SET local_path='changed'")
    seeded.commit()
    item = seeded.execute('SELECT evaluation_id FROM RegradeItems WHERE job_id=?', (job,)).fetchone()[0]
    with pytest.raises(ValueError, match='not eligible|source changed'):
        repair_storage_failures(seeded, job, [item],
            confirmed_missing_columns=['RegradeItems.result_evaluation_sha256'],
            exclude_programs=['VA'] if obstacle == 'excluded_program' else [])
    assert seeded.execute('SELECT COUNT(*) FROM RegradeRepairHistory').fetchone()[0] == 0


def test_additive_postgres_migration_preserves_grades_and_is_repeatable(seeded):
    if seeded.backend != 'postgres':
        pytest.skip('Run on the explicitly configured disposable PostgreSQL database')
    before = [tuple(r) for r in seeded.execute(
        'SELECT evaluation_id,grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()]
    for column in ('budget_usage_json', 'expected_evaluation_sha256', 'expected_source_sha256',
                   'result_evaluation_sha256', 'next_attempt_at'):
        seeded.execute('ALTER TABLE RegradeItems DROP COLUMN '+column)
    seeded.execute('DROP TABLE RegradeAttemptHistory')
    seeded.execute('DROP TABLE RegradeRepairHistory')
    seeded.commit()
    assert jobs.recovery_schema_missing(seeded)
    migration = (Path(__file__).resolve().parents[1] /
                 'deployment/migrations/20261023_review_recovery.sql').read_text()
    for _ in range(2):
        seeded.executescript(migration)
        seeded.commit()
        assert jobs.recovery_schema_missing(seeded) == []
        after = [tuple(r) for r in seeded.execute(
            'SELECT evaluation_id,grading_json FROM CallEvaluations ORDER BY evaluation_id').fetchall()]
        assert after == before
