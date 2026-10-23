import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import db
import api.failed_calls as failed

@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.setattr(failed,'process_regrade_batch',lambda *args,**kwargs: None)
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'failed.db')
    monkeypatch.setenv('DATABASE_URL','')
    db.init_db()
    conn=db.get_connection()
    for number,result,error in [(1,'REVIEW_REQUIRED','Provider timeout'),(2,'FAIL',None),(3,'PASS',None)]:
        now=db.utc_now()
        conn.execute('''INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
            latest_segment_received_at,group_status,ready_after,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)''', (f'g{number}','test','test','test',now,'completed',now,now,now))
        conn.execute('''INSERT INTO CallEvaluations(evaluation_id,call_uuid,call_group_id,overall_status,final_result,processing_error,calibration_program) VALUES(?,?,?,?,?,?,?)''',(number,f'g{number}',f'g{number}',result,result,error,'DEBT'))
        conn.execute('''INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,remote_modified_at,status,raw_disposition,metadata_json,discovered_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',('test',f'r{number}',f'{number}.mp3',f'g{number}',1,1,'completed','XFER','{}',db.utc_now(),db.utc_now()))
    conn.commit();conn.close()
    monkeypatch.setattr(failed,'combined_group_transcript',lambda conn,group:('Stored transcript',[],{'timestamp_segments':[{'start':0,'text':'Example'}]}))

def test_failed_list_excludes_qa_fail_and_success(store):
    page=failed.failed_calls_page()
    assert page['total']==1
    assert [row['evaluation_id'] for row in page['items']]==[1]

def test_targeted_retry_queues_one_call_and_preserves_saved_grade(store):
    result=failed.queue_failed_call(1)
    conn=db.get_connection()
    rows=conn.execute('SELECT evaluation_id,status FROM RegradeItems').fetchall()
    assert [(r['evaluation_id'],r['status']) for r in rows]==[(1,'queued')]
    assert conn.execute('SELECT processing_error FROM CallEvaluations WHERE evaluation_id=1').fetchone()[0]=='Provider timeout'
    assert result['status']=='queued'
    conn.close()

def test_repeated_request_reuses_active_attempt(store):
    first=failed.queue_failed_call(1);second=failed.queue_failed_call(1)
    assert first['job_id']==second['job_id']
    assert second['already_queued'] is True

@pytest.mark.parametrize('evaluation_id',[2,3,999])
def test_nonfailed_or_missing_call_cannot_be_regraded(store,evaluation_id):
    with pytest.raises(HTTPException) as exc:failed.queue_failed_call(evaluation_id)
    assert exc.value.status_code==409

def test_missing_timestamps_prevents_queue(store,monkeypatch):
    monkeypatch.setattr(failed,'combined_group_transcript',lambda *args:('Transcript',[],{}))
    with pytest.raises(HTTPException,match='timestamps'):failed.queue_failed_call(1)
    conn=db.get_connection();assert conn.execute('SELECT COUNT(*) FROM RegradeJobs').fetchone()[0]==0;conn.close()

def test_idr_is_not_enabled_by_recovery(store):
    conn=db.get_connection();conn.execute("UPDATE CallEvaluations SET calibration_program='IDR' WHERE evaluation_id=1");conn.commit();conn.close()
    with pytest.raises(HTTPException,match='scope'):failed.queue_failed_call(1)

def client(viewer=lambda:'anonymous'):
    app=FastAPI();app.include_router(failed.create_failed_calls_router(viewer));return TestClient(app)

def test_readonly_service_does_not_accept_regrades(store,monkeypatch):
    monkeypatch.delenv('FAILED_CALLS_REGRADING_ENABLED',raising=False)
    c=client();assert c.get('/api/v1/failed-calls').json()['writes_enabled'] is False
    assert c.post('/api/v1/failed-calls/1/regrade').status_code==403

def test_dashboard_authorization_is_still_required(store,monkeypatch):
    monkeypatch.setenv('FAILED_CALLS_REGRADING_ENABLED','true')
    def denied():raise HTTPException(401,'Authentication required')
    assert client(denied).post('/api/v1/failed-calls/1/regrade').status_code==401

def test_progress_reports_specific_attempt(store,monkeypatch):
    monkeypatch.setenv('FAILED_CALLS_REGRADING_ENABLED','true')
    c=client();job=c.post('/api/v1/failed-calls/1/regrade').json()['job_id']
    assert c.get(f'/api/v1/failed-calls/1/regrade/{job}').json()['status']=='queued'
    assert c.get(f'/api/v1/failed-calls/2/regrade/{job}').status_code==404

def test_processing_error_is_not_reported_as_success(store,monkeypatch):
    monkeypatch.setenv('FAILED_CALLS_REGRADING_ENABLED','true')
    c=client();job=c.post('/api/v1/failed-calls/1/regrade').json()['job_id']
    conn=db.get_connection();conn.execute("UPDATE RegradeItems SET status='review_required' WHERE job_id=?",(job,));conn.commit();conn.close()
    result=c.get(f'/api/v1/failed-calls/1/regrade/{job}').json()
    assert result['status']=='failed'
    assert result['error']=='Provider timeout'

def test_worker_processes_targeted_queue_with_audit_history(store,monkeypatch):
    import timestamp_regrade
    monkeypatch.setattr(timestamp_regrade,'combined_group_transcript',lambda *args:('Stored transcript',[],{'call_group_id':'g1','timestamp_segments':[{'start':0,'text':'Example'}]}))
    monkeypatch.setattr(timestamp_regrade,'QAEngine',lambda:object())
    monkeypatch.setattr(timestamp_regrade,'evaluate_routed_call',lambda *args:{'program':'DEBT','loan_type':'DEBT','overall_status':'PASS','score':80})
    job=failed.queue_failed_call(1)
    result=timestamp_regrade.process_regrade_batch(1,job_id=job['job_id'])
    assert result['selected']==1
    assert result['completed']+result['review_required']==1
    conn=db.get_connection()
    assert conn.execute('SELECT COUNT(*) FROM EvaluationGradeHistory WHERE evaluation_id=1').fetchone()[0]==1
    assert conn.execute('SELECT COUNT(*) FROM RegradeItems').fetchone()[0]==1
    conn.close()


def test_regrade_preserves_calibration_contract_and_previous_grade_history(store, monkeypatch):
    import json
    import timestamp_regrade
    from test_evidence_authority_contract import pipeline
    from calibration_profiles.debt import PROFILE
    analysis = pipeline(monkeypatch, missing_answer=True)
    old = {'calibration_version': PROFILE.version, 'criteria': [{'status': 'review_required', 'rationale': 'Historical hold'}]}
    conn = db.get_connection()
    conn.execute('UPDATE CallEvaluations SET grading_json=?,rubric_version=? WHERE evaluation_id=1', (json.dumps(old), PROFILE.version))
    conn.commit(); conn.close()
    monkeypatch.setattr(timestamp_regrade, 'combined_group_transcript', lambda *args: ('Synthetic transcript', [], {'call_group_id': 'g1', 'timestamp_segments': [{'start': 0, 'text': 'Synthetic'}]}))
    monkeypatch.setattr(timestamp_regrade, 'QAEngine', lambda: object())
    monkeypatch.setattr(timestamp_regrade, 'evaluate_routed_call', lambda *args: analysis)
    job = failed.queue_failed_call(1)
    assert timestamp_regrade.process_regrade_batch(1, job_id=job['job_id'])['review_required'] == 1
    conn = db.get_connection()
    try:
        row = conn.execute('SELECT grading_json,rubric_version FROM CallEvaluations WHERE evaluation_id=1').fetchone()
        saved = json.loads(row['grading_json'])
        assert saved['calibration_version'] == saved['rubric_version'] == row['rubric_version'] == PROFILE.version
        assert saved['criteria'] == analysis['criteria']
        historical = json.loads(conn.execute('SELECT snapshot_json FROM EvaluationGradeHistory WHERE evaluation_id=1').fetchone()[0])
        assert json.loads(historical['grading_json']) == old
        assert conn.execute('SELECT calibration_version FROM RegradeItems WHERE job_id=?', (job['job_id'],)).fetchone()[0] == PROFILE.version
    finally:
        conn.close()


def test_concurrent_requests_queue_only_one_attempt(store):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(failed.queue_failed_call,[1,1]))
    assert results[0]['job_id']==results[1]['job_id']
    conn=db.get_connection();assert conn.execute('SELECT COUNT(*) FROM RegradeItems').fetchone()[0]==1;conn.close()

def test_unrelated_active_job_blocks_new_attempt(store):
    conn=db.get_connection();now=db.utc_now()
    conn.execute("INSERT INTO RegradeJobs(grading_version,status,created_at,updated_at) VALUES(?,'paused',?,?)",('test',now,now));conn.commit();conn.close()
    with pytest.raises(HTTPException,match='Another regrade job'):failed.queue_failed_call(1)


def test_internal_anonymous_dashboard_can_queue_without_reviewer_login(store,monkeypatch):
    monkeypatch.setenv('FAILED_CALLS_REGRADING_ENABLED','true')
    c=client()
    listing=c.get('/api/v1/failed-calls').json()
    assert listing['writes_enabled'] is True
    assert 'authentication_required' not in listing
    result=c.post('/api/v1/failed-calls/1/regrade')
    assert result.status_code==200
    assert result.json()['status']=='queued'

def test_click_dispatches_only_its_job_without_starting_ingestion(store,monkeypatch):
    monkeypatch.setenv('FAILED_CALLS_REGRADING_ENABLED','true')
    dispatched=[]
    monkeypatch.setattr(failed,'process_regrade_batch',lambda limit,job_id:dispatched.append((limit,job_id)))
    response=client().post('/api/v1/failed-calls/1/regrade')
    assert response.status_code==200
    assert dispatched==[(1,response.json()['job_id'])]

def test_paused_attempt_returns_actionable_error_instead_of_waiting_forever(store):
    result=failed.queue_failed_call(1)
    conn=db.get_connection();conn.execute("UPDATE RegradeJobs SET status='paused' WHERE job_id=?",(result['job_id'],));conn.commit();conn.close()
    with pytest.raises(HTTPException,match='paused regrade job'):failed.queue_failed_call(1)
