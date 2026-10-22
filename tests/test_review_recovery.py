import copy
import json
import os
from urllib.parse import urlparse
from types import SimpleNamespace

import pytest

import db
import timestamp_regrade as jobs
from evidence_timestamps import validate_criterion_evidence
from grading_budget import Budget, BudgetExceeded, bounded_grading, budget_client
from review_backlog import snapshot, compare, digest, validation_metrics
from review_recovery import plan, create, rollback


def row(n=1, **changes):
    return dict(evaluation_id=n, call_group_id=f'g{n}', call_uuid=f'g{n}',
                grading_json=json.dumps({'criteria': [{'criterion_id': 'VA_RECORDED_LINE',
                    'status': 'review_required', 'rationale': 'Evidence excerpt mismatch'}]}),
                overall_status='REVIEW_REQUIRED', calibration_program='VA',
                transcription_text='a complete source conversation', **changes)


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
        conn.execute('TRUNCATE RegradeItems,RegradeJobs,EvaluationGradeHistory,EvaluationReviews,CallEvaluations,CallGroupRecordings,CallGroups,IngestedRecordings,RegradeClaims RESTART IDENTITY CASCADE')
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
                           {'program':'VA','review_required':True,'criteria':[dict(criterion_id='A',status='review_required')]})
    conn.commit()
    def combined(conn, group):
        return ('a complete source conversation', [], {'call_group_id':group,
                'timestamp_segments':[dict(start=0,end=10,text='a complete source conversation',speaker_role_reviewed=True)],
                'audio_duration_seconds':10, 'transcript_status':'completed'})
    monkeypatch.setattr(jobs, 'combined_group_transcript', combined)
    monkeypatch.setattr(jobs, 'evaluate_routed_call', lambda *args: dict(program='VA',score=90,
        overall_status='PASS', criteria=[dict(criterion_id='A',status='pass',evidence_verified=True)]))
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
        return dict(score=90,program='VA',overall_status='PASS')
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
    seeded.execute("UPDATE RegradeItems SET updated_at='2000-01-01T00:00:00+00:00' WHERE job_id=?",(job,));seeded.commit()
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
        return dict(score=90,program='VA',overall_status='PASS')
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
        return dict(score=90,program='VA',overall_status='PASS')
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
