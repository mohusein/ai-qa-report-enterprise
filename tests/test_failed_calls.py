import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import db
import api.failed_calls as failed
import ingestion.failed_call_recovery as recovery
original_recover = recovery.recover_call_recordings

@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.setattr(failed,'process_regrade_batch',lambda *args,**kwargs: None)
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'failed.db')
    monkeypatch.setenv('DATABASE_URL','')
    db.init_db()
    conn=db.get_connection()
    for number,result,error in [(1,'REVIEW_REQUIRED','Provider timeout'),(2,'FAIL',None),(3,'PASS',None)]:
        conn.execute('''INSERT INTO CallEvaluations(evaluation_id,call_uuid,call_group_id,overall_status,final_result,processing_error,calibration_program) VALUES(?,?,?,?,?,?,?)''',(number,f'g{number}',f'g{number}',result,result,error,'DEBT'))
        conn.execute('''INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,remote_modified_at,status,raw_disposition,metadata_json,discovered_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',('test',f'r{number}',f'{number}.mp3',f'g{number}',1,1,'completed','XFER','{}',db.utc_now(),db.utc_now()))
    conn.commit();conn.close()
    monkeypatch.setattr(recovery,'recover_call_recordings',lambda *args,**kwargs:None)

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

def test_missing_timestamps_queues_recovery_instead_of_rejecting_the_click(store):
    assert failed.queue_failed_call(1)['status']=='queued'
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


def test_concurrent_requests_queue_only_one_attempt(store):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(failed.queue_failed_call,[1,1]))
    assert results[0]['job_id']==results[1]['job_id']
    conn=db.get_connection();assert conn.execute('SELECT COUNT(*) FROM RegradeItems').fetchone()[0]==1;conn.close()

def test_unrelated_paused_job_does_not_block_targeted_attempt(store):
    conn=db.get_connection();now=db.utc_now()
    conn.execute("INSERT INTO RegradeJobs(grading_version,status,created_at,updated_at) VALUES(?,'paused',?,?)",('test',now,now));conn.commit();conn.close()
    assert failed.queue_failed_call(1)['status']=='queued'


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


def test_missing_audio_recovery_fails_clearly(store,monkeypatch,tmp_path):
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    conn=db.get_connection()
    with pytest.raises(RuntimeError,match='stored audio is unavailable'):original_recover(conn,'g1')
    conn.close()

def test_transcription_recovery_then_grading_preserves_history(store,monkeypatch,tmp_path):
    import json
    from types import SimpleNamespace
    import timestamp_regrade
    audio=tmp_path/'source.wav';audio.write_bytes(b'test-only-audio')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    result=SimpleNamespace(segments_as_dicts=lambda:[{'start':0,'end':1,'text':'Example transcript','speaker':'Agent'}],provider='test',model='test')
    engine=SimpleNamespace(last_transcription_result=result)
    monkeypatch.setattr(recovery,'QAEngine',lambda:engine)
    transcribed=[]
    def transcribe(engine,path,metadata):
        assert path!=audio and path.is_file()
        transcribed.append(str(path))
        return 'Example transcript',{'audio_duration_seconds':10.0,'transcription_status':'completed'}
    monkeypatch.setattr(recovery,'transcribe_validated_audio',transcribe)
    monkeypatch.setattr(recovery,'recover_call_recordings',original_recover)
    monkeypatch.setattr(timestamp_regrade,'QAEngine',lambda:object())
    monkeypatch.setattr(timestamp_regrade,'evaluate_routed_call',lambda *args:{'program':'DEBT','loan_type':'DEBT','score':80,'overall_status':'PASS'})
    conn=db.get_connection()
    conn.execute("UPDATE IngestedRecordings SET local_path=? WHERE call_group_id='g1'",(str(audio),))
    conn.execute("INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,latest_segment_received_at,group_status,ready_after,created_at,updated_at) VALUES('g1','test','test','test','test','completed','test','test','test')")
    conn.execute("INSERT INTO CallGroupRecordings(call_group_id,ingestion_id,segment_order,created_at) VALUES('g1',1,1,'test')")
    conn.commit();conn.close()
    job=failed.queue_failed_call(1)
    report=timestamp_regrade.process_regrade_batch(1,job_id=job['job_id'])
    assert report['selected']==1 and report['failed']==0
    assert len(transcribed)==1
    conn=db.get_connection()
    row=conn.execute('SELECT transcription_text,transcription_segments_json,processing_token FROM IngestedRecordings WHERE ingestion_id=1').fetchone()
    assert row['transcription_text']=='Example transcript'
    assert json.loads(row['transcription_segments_json'])[0]['text']=='Example transcript'
    assert row['processing_token'] is None
    assert conn.execute('SELECT COUNT(*) FROM EvaluationGradeHistory WHERE evaluation_id=1').fetchone()[0]==1
    conn.close()

def test_recovery_provider_failure_releases_recording_without_erasing_transcript(store,monkeypatch,tmp_path):
    audio=tmp_path/'source.wav';audio.write_bytes(b'test-only')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'QAEngine',lambda:object())
    def fail(*args):raise RuntimeError('Provider unavailable')
    monkeypatch.setattr(recovery,'transcribe_validated_audio',fail)
    conn=db.get_connection();conn.execute("UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1",(str(audio),));conn.commit()
    with pytest.raises(RuntimeError,match='Provider unavailable'):original_recover(conn,'g1')
    row=conn.execute('SELECT status,processing_token,transcription_text FROM IngestedRecordings WHERE ingestion_id=1').fetchone()
    assert row['status']=='completed' and row['processing_token'] is None and row['transcription_text'] is None
    conn.close()

def test_valid_transcript_is_reused_without_transcription_request(store,monkeypatch):
    import json
    def forbidden(*args):raise AssertionError('Existing transcript must not be transcribed again')
    monkeypatch.setattr(recovery,'transcribe_validated_audio',forbidden)
    conn=db.get_connection();conn.execute('UPDATE IngestedRecordings SET transcription_text=?,transcription_segments_json=?,metadata_json=? WHERE ingestion_id=1',('Example',json.dumps([{'start':0,'end':1,'text':'Example'}]),json.dumps({'audio_duration_seconds':10})));conn.commit()
    original_recover(conn,'g1');conn.close()


@pytest.mark.parametrize('error_field', ['processing_error', 'regrade_error'])
def test_ringback_with_previous_empty_asr_finishes_without_model_and_preserves_history(store,monkeypatch,tmp_path,error_field):
    import json
    import timestamp_regrade
    audio=tmp_path/'ring.wav';audio.write_bytes(b'test-fixture')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'has_ringback',lambda path:True)
    monkeypatch.setattr(recovery,'recover_call_recordings',original_recover)
    def forbidden(*args):raise AssertionError('No transcription or grading model should run')
    monkeypatch.setattr(recovery,'QAEngine',forbidden)
    monkeypatch.setattr(timestamp_regrade,'QAEngine',forbidden)
    monkeypatch.setattr(timestamp_regrade,'combined_group_transcript',lambda *args:('',[],{'call_group_id':'g1'}))
    conn=db.get_connection()
    conn.execute("UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1",(str(audio),))
    conn.execute(f"UPDATE CallEvaluations SET qa_score=100,{error_field}='EmptyTranscriptionError: No usable speech' WHERE evaluation_id=1")
    conn.commit();conn.close()
    job=failed.queue_failed_call(1,ringing_only_confirmed=True)
    report=timestamp_regrade.process_regrade_batch(1,job_id=job['job_id'])
    assert report['completed']==1 and report['failed']==0
    conn=db.get_connection()
    row=conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=1').fetchone()
    assert row['final_result']=='NON_GRADABLE' and row['qa_score'] is None
    assert row['processing_error'] is None and row['regrade_error'] is None
    history=conn.execute('SELECT snapshot_json FROM EvaluationGradeHistory WHERE evaluation_id=1').fetchone()
    assert json.loads(history[0])['qa_score']==100
    recording=conn.execute('SELECT processing_token,transcription_text FROM IngestedRecordings WHERE ingestion_id=1').fetchone()
    assert recording['processing_token'] is None and recording['transcription_text'] is None
    conn.close()
    assert failed.failed_calls_page()['total']==0
    progress=client().get(f"/api/v1/failed-calls/1/regrade/{job['job_id']}").json()
    assert progress['status']=='completed' and 'Ringing only' in progress['non_gradable_reason_detail']


def test_ringback_without_empty_asr_still_requires_transcription(store,monkeypatch,tmp_path):
    audio=tmp_path/'ring.wav';audio.write_bytes(b'test-fixture')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'has_ringback',lambda path:True)
    monkeypatch.setattr(recovery,'QAEngine',lambda:object())
    def unavailable(*args):raise RuntimeError('Provider unavailable')
    monkeypatch.setattr(recovery,'transcribe_validated_audio',unavailable)
    conn=db.get_connection();conn.execute('UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1',(str(audio),));conn.commit()
    with pytest.raises(RuntimeError,match='Provider unavailable'):original_recover(conn,'g1')
    conn.close()


def test_ringback_and_empty_asr_do_not_automatically_discard_call(store,monkeypatch,tmp_path):
    audio=tmp_path/'ring.wav';audio.write_bytes(b'test-fixture')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'has_ringback',lambda path:True)
    monkeypatch.setattr(recovery,'QAEngine',lambda:object())
    def empty(*args):raise recovery.EmptyTranscriptionError('No speech')
    monkeypatch.setattr(recovery,'transcribe_validated_audio',empty)
    conn=db.get_connection();conn.execute('UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1',(str(audio),));conn.commit()
    with pytest.raises(recovery.EmptyTranscriptionError,match='Mark ringing only'):original_recover(conn,'g1')
    assert conn.execute('SELECT final_result FROM CallEvaluations WHERE evaluation_id=1').fetchone()[0]=='REVIEW_REQUIRED'
    conn.close()


def test_confirmation_cannot_bypass_audio_verification_or_invoke_models(store,monkeypatch,tmp_path):
    audio=tmp_path/'voice.wav';audio.write_bytes(b'test-fixture')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'has_ringback',lambda path:False)
    def forbidden(*args):raise AssertionError('Confirmation must never invoke a model')
    monkeypatch.setattr(recovery,'QAEngine',forbidden)
    conn=db.get_connection();conn.execute('UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1',(str(audio),));conn.commit()
    with pytest.raises(RuntimeError,match='confirmation requires'):original_recover(conn,'g1',ringing_confirmed=True)
    conn.close()


def test_repeated_regrade_of_known_empty_ringback_does_not_spend_more_credits(store,monkeypatch,tmp_path):
    audio=tmp_path/'ring.wav';audio.write_bytes(b'test-fixture')
    monkeypatch.setattr(recovery,'INGEST_DIR',str(tmp_path))
    monkeypatch.setattr(recovery,'has_ringback',lambda path:True)
    def forbidden(*args):raise AssertionError('Known ringing must not be retranscribed')
    monkeypatch.setattr(recovery,'QAEngine',forbidden)
    conn=db.get_connection()
    conn.execute('UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1',(str(audio),))
    conn.execute("UPDATE CallEvaluations SET regrade_error='EmptyTranscriptionError: No speech' WHERE evaluation_id=1")
    conn.commit()
    with pytest.raises(recovery.EmptyTranscriptionError,match='Mark ringing only'):original_recover(conn,'g1')
    conn.close()

def test_recovery_heartbeat_prevents_stale_worker_reclaim(store, monkeypatch, tmp_path):
    import json
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    audio = tmp_path / 'source.wav'
    audio.write_bytes(b'test-only')
    monkeypatch.setattr(recovery, 'INGEST_DIR', str(tmp_path))
    heartbeats = []
    heartbeat_type = recovery.RecordingHeartbeat

    def heartbeat(*args):
        instance = heartbeat_type(*args)
        heartbeats.append(instance)
        return instance

    monkeypatch.setattr(recovery, 'RecordingHeartbeat', heartbeat)

    def probe(path):
        other = db.get_connection()
        try:
            old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
            other.execute('UPDATE IngestedRecordings SET updated_at=? WHERE ingestion_id=1', (old,))
            other.commit()
            heartbeats[0]._refresh()
            assert db.recover_stale_processing(other, 30) == 0
        finally:
            other.close()
        return SimpleNamespace(duration_seconds=10.0)

    monkeypatch.setattr(recovery, 'probe_audio_format', probe)
    conn = db.get_connection()
    try:
        conn.execute('''UPDATE IngestedRecordings SET local_path=?,transcription_text=?,
            transcription_segments_json=? WHERE ingestion_id=1''',
            (str(audio), 'Example', json.dumps([{'start': 0, 'end': 1, 'text': 'Example'}])))
        conn.commit()
        original_recover(conn, 'g1')
        row = conn.execute('SELECT processing_token,status FROM IngestedRecordings WHERE ingestion_id=1').fetchone()
        assert row['processing_token'] is None and row['status'] == 'completed'
        assert heartbeats[0]._stop_event.is_set()
    finally:
        conn.close()


def test_recovery_does_not_release_another_workers_claim(store, monkeypatch, tmp_path):
    audio = tmp_path / 'source.wav'
    audio.write_bytes(b'test-only')
    monkeypatch.setattr(recovery, 'INGEST_DIR', str(tmp_path))
    monkeypatch.setattr(recovery, 'QAEngine', lambda: object())

    def lose_ownership(*args):
        other = db.get_connection()
        try:
            other.execute("UPDATE IngestedRecordings SET processing_token='replacement' WHERE ingestion_id=1")
            other.commit()
        finally:
            other.close()
        raise RuntimeError('Provider unavailable')

    monkeypatch.setattr(recovery, 'transcribe_validated_audio', lose_ownership)
    conn = db.get_connection()
    try:
        conn.execute('UPDATE IngestedRecordings SET local_path=? WHERE ingestion_id=1', (str(audio),))
        conn.commit()
        with pytest.raises(RuntimeError, match='Provider unavailable'):
            original_recover(conn, 'g1')
        row = conn.execute('SELECT processing_token,status FROM IngestedRecordings WHERE ingestion_id=1').fetchone()
        assert row['processing_token'] == 'replacement' and row['status'] == 'transcribing'
    finally:
        conn.close()
