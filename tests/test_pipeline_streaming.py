"""Streaming and provider-boundary regressions using synthetic call data only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sys
import time
from types import SimpleNamespace

import httpx
import pytest


def test_transfer_discovery_yields_before_enriching_remaining_calls(monkeypatch):
    import ingestion.vicidial_connector as module
    calls = [dict(lead_id=str(i), uniqueid=f"call-{i}", status="XFER", call_date=datetime(2026,10,i+1)) for i in range(3)]
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, sql, params): self.sql=sql
        def fetchall(self): return [] if self.sql.startswith("SHOW") else calls[::-1]
    source = SimpleNamespace(cursor=Cursor)
    connector = module.VicidialRecordingConnector(source_name="vicidial_blue")
    resolved = []
    def find(source, identity):
        resolved.append(identity)
        return dict(recording_id=identity, location=f"http://synthetic.invalid/{identity}.mp3", length_in_sec=60)
    monkeypatch.setattr(connector, "_find_recording", find)
    monkeypatch.setattr(connector, "_resolve_final_disposition", lambda *a, **k: {"status":"XFER"})
    monkeypatch.setattr(connector, "_enrich_call", lambda *a: {})
    monkeypatch.setattr(module, "resolve_boberdoo_client", lambda *a, **k: {})
    monkeypatch.setattr(module.config, "VICIDIAL_TRANSFER_ONLY", True)
    monkeypatch.setattr(module.config, "VICIDIAL_ENABLED_CAMPAIGNS", set())
    stream = iter(connector.discover(source))
    assert resolved == []
    assert next(stream).lead_id == "0"
    assert resolved == ["call-0"]
    assert next(stream).lead_id == "1"
    assert resolved == ["call-0","call-1"]
    stream.close()
    assert "call-2" not in resolved


def test_bounded_sync_does_not_fetch_or_enrich_after_download_limit(tmp_path, monkeypatch):
    import db
    import ingestion.vicidial_connector as module
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path/"bounded.db")
    monkeypatch.setattr(module, "INGEST_DIR", tmp_path/"audio")
    monkeypatch.setattr(module.config, "ENABLE_VICIDIAL_FTP_RECORDINGS", False)
    connector = module.VicidialRecordingConnector(source_name="synthetic", max_downloads=1)
    monkeypatch.setattr(connector, "connect_source", lambda: SimpleNamespace(close=lambda:None))
    def discover(_):
        yield module.VicidialRecording(recording_id="1",filename="1.mp3",location="http://synthetic.invalid/1.mp3",
            start_time=datetime(2026,10,1), lead_id="1", agent_username="synthetic", vicidial_id="call-1", length_in_sec=60, raw_disposition="XFER",qa_disposition_eligible=True)
        raise AssertionError("download limit must stop upstream discovery")
    monkeypatch.setattr(connector, "discover", discover)
    def download(_, path):
        path.write_bytes(b"synthetic")
        return 9
    monkeypatch.setattr(connector,"_download",download)
    assert connector.sync_once()["downloaded"] == 1


@pytest.mark.parametrize("status",[408,429,500,503])
def test_remote_backpressure_requeues_instead_of_consuming_processing_attempts(tmp_path,monkeypatch,status):
    import transcription
    monkeypatch.setattr(transcription.config,"WHISPER_API_URL","http://synthetic.invalid")
    monkeypatch.setattr(transcription.config,"WHISPER_API_KEY","synthetic")
    audio=tmp_path/"synthetic.wav";audio.write_bytes(b"synthetic")
    monkeypatch.setattr(httpx,"post",lambda *a,**k:httpx.Response(status,request=httpx.Request("POST","http://synthetic.invalid")))
    with pytest.raises(transcription.WhisperServiceUnavailable):
        transcription.RemoteWhisperTranscriptionProvider().transcribe(str(audio))


def test_metadata_routing_failure_never_requests_agent_model(monkeypatch):
    import ingestion.worker as worker
    class Engine:
        def extract_agent_name(self,*args): raise AssertionError("unrouted calls need no model request")
    monkeypatch.setattr(worker,"select_calibration",lambda *a:{"selected_calibration":None})
    assert worker.evaluate_routed_call(Engine(),"synthetic",{})["overall_status"] == "REVIEW_REQUIRED"


def test_agent_enrichment_outage_does_not_block_routed_grading(monkeypatch):
    import ingestion.worker as worker
    class Engine:
        def extract_agent_name(self,*args): raise TimeoutError("private provider details")
    monkeypatch.setattr(worker,"select_calibration",lambda *a:{"selected_calibration":"DEBT"})
    captured={}
    def grade(text, metadata, **kwargs):
        captured.update(metadata)
        return {"overall_status":"PASS"}
    monkeypatch.setattr(worker,"grade_program_call",grade)
    assert worker.evaluate_routed_call(Engine(),"synthetic",{"agent_username":"synthetic"})["overall_status"] == "PASS"
    assert captured["agent_name_source"] == "username_fallback"
    assert captured["spoken_agent_name"] is None
    assert captured["agent_identity_enrichment_error"] == "TimeoutError"
    assert "private" not in str(captured)


def test_shared_engine_transport_is_initialized_once_with_bounded_waits(monkeypatch):
    import engine
    constructors=[]
    client=object()
    def create(**kwargs):
        constructors.append(kwargs)
        time.sleep(.01)
        return client
    monkeypatch.setattr(engine,"ai_client",None)
    monkeypatch.setattr(engine,"QA_PROVIDER","openai")
    monkeypatch.setattr(engine,"OPENAI_API_KEY","synthetic")
    monkeypatch.setitem(sys.modules,"openai",SimpleNamespace(OpenAI=create))
    with ThreadPoolExecutor(max_workers=16) as pool:
        assert all(item is client for item in pool.map(lambda _:engine.get_openai_client(),range(100)))
    assert len(constructors)==1
    assert constructors[0]["timeout"] == engine.QA_REQUEST_TIMEOUT_SECONDS
    assert constructors[0]["max_retries"] == engine.QA_REQUEST_MAX_RETRIES


def test_scheduler_immediately_continues_full_successful_batches(monkeypatch):
    import vicidial_db_sync as sync
    monkeypatch.setattr(sync,"VICIDIAL_SYNC_INTERVAL_SECONDS",300)
    assert sync.scheduled_sync_delay({"blue":{"downloaded":100,"failed":0}},100)==1
    for result in [{},{"status":"already_running"},{"blue":{"downloaded":99}},
                   {"blue":{"downloaded":100,"failed":1}}]:
        assert sync.scheduled_sync_delay(result,100)==300


def test_authoritative_agent_name_avoids_a_redundant_model_call(monkeypatch):
    import ingestion.worker as worker
    class Engine:
        def extract_agent_name(self,*args): raise AssertionError("redundant model request")
    monkeypatch.setattr(worker,"select_calibration",lambda *a:{"selected_calibration":"DEBT"})
    captured={}
    def grade(text,metadata,**kwargs):
        captured.update(metadata)
        return {"overall_status":"REVIEW_REQUIRED"}
    monkeypatch.setattr(worker,"grade_program_call",grade)
    result=worker.evaluate_routed_call(Engine(),"synthetic",{"metadata_agent_name":"Synthetic Agent"})
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert captured["agent_name_source"] == "vicidial_full_name_fallback"
    assert captured["spoken_agent_name"] is None
    assert "agent_identity_enrichment_error" not in captured


def test_legacy_archive_pages_past_500_without_materializing_the_window(monkeypatch):
    import ingestion.vicidial_connector as module
    monkeypatch.setattr(module.config,"VICIDIAL_TRANSFER_ONLY",False)
    requests=[]
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,sql,params):
            requests.append(params)
            self.offset=params[-1]
        def fetchall(self):
            return [dict(recording_id=str(i),filename=f"{i}.mp3",location=f"http://synthetic.invalid/{i}.mp3")
                    for i in range(self.offset,min(self.offset+500,1200))]
    connector=module.VicidialRecordingConnector(source_name="synthetic",max_downloads=100)
    stream=iter(connector.discover(SimpleNamespace(cursor=Cursor)))
    assert requests==[]
    assert next(stream).recording_id=="0"
    assert len(requests)==1
    rest=list(stream)
    assert len(rest)==1199
    assert [params[-1] for params in requests]==[0,500,1000]


def test_live_pipeline_streams_3237_calls_between_bounded_stages(monkeypatch):
    from queue import Queue,Empty
    import threading
    import ingestion_worker as runner
    incoming,ready=Queue(),Queue()
    for i in range(3237):incoming.put(i)
    completed=set()
    lock=threading.Lock()
    stop=threading.Event()
    first_grade=threading.Event()
    producer_finished=threading.Event()
    def batch(*,limit,stage,initialize):
        if stage=="backup":return {"selected":0}
        try:item=(incoming if stage=="transcription" else ready).get_nowait()
        except Empty:return {"selected":0}
        if stage=="transcription":
            if item==100:
                assert first_grade.wait(10),"grading did not stream while transcription was still active"
            ready.put(item)
            if item==3236:producer_finished.set()
            return {"selected":1}
        first_grade.set()
        with lock:
            assert item not in completed
            completed.add(item)
            if len(completed)==3237:stop.set()
        return {"selected":0,"groups_graded":1}
    monkeypatch.setattr(runner,"DATABASE_URL","postgresql://synthetic")
    monkeypatch.setattr(runner,"init_db",lambda:None)
    monkeypatch.setattr(runner,"process_downloaded_batch",batch)
    monkeypatch.setattr(runner,"process_regrade_batch",lambda **k:{"selected":0})
    monkeypatch.setattr(runner,"INGESTION_WORKER_POLL_SECONDS",0)
    thread=threading.Thread(target=runner.run_worker_pool,args=(stop,))
    thread.start()
    try:
        thread.join(20)
        assert not thread.is_alive()
        assert len(completed)==3237
        assert producer_finished.is_set()
    finally:
        stop.set();thread.join(10)


def test_stable_recording_identity_lookup_uses_an_index_after_upgrade(tmp_path,monkeypatch):
    import db
    monkeypatch.delenv("DATABASE_URL",raising=False)
    monkeypatch.setattr(db.config,"DATABASE_URL","")
    monkeypatch.setattr(db,"DB_PATH",tmp_path/"identity-index.db")
    db.init_db()
    conn=db.get_connection()
    conn.execute("DROP INDEX idx_ingestion_source_record")
    conn.commit();conn.close()
    db.init_db()
    conn=db.get_connection()
    try:
        plan=conn.execute("EXPLAIN QUERY PLAN SELECT ingestion_id,status FROM IngestedRecordings WHERE source=? AND record_id=? LIMIT 1",("synthetic","123")).fetchall()
        assert "idx_ingestion_source_record" in str([tuple(row) for row in plan])
    finally:conn.close()


def test_source_connection_outage_does_not_leak_qa_connection(monkeypatch):
    import ingestion.vicidial_connector as module
    from unittest.mock import Mock
    qa=Mock()
    monkeypatch.setattr(module,"init_db",lambda:None)
    monkeypatch.setattr(module,"get_connection",lambda:qa)
    connector=module.VicidialRecordingConnector(source_name="synthetic")
    def fail():raise ConnectionError("synthetic source unavailable")
    monkeypatch.setattr(connector,"connect_source",fail)
    with pytest.raises(ConnectionError):connector.sync_once()
    qa.close.assert_called_once()


def test_source_close_failure_still_closes_qa_connection(monkeypatch):
    import ingestion.vicidial_connector as module
    from unittest.mock import Mock
    qa=Mock();source=Mock()
    source.close.side_effect=ConnectionError("synthetic close failure")
    monkeypatch.setattr(module,"init_db",lambda:None)
    monkeypatch.setattr(module,"get_connection",lambda:qa)
    connector=module.VicidialRecordingConnector(source_name="synthetic")
    monkeypatch.setattr(connector,"connect_source",lambda:source)
    monkeypatch.setattr(connector,"discover",lambda _:iter([]))
    with pytest.raises(ConnectionError):connector.sync_once()
    qa.close.assert_called_once()


def test_transient_grading_requeues_without_starving_other_calls_or_spending_attempts(tmp_path,monkeypatch):
    import json
    import db
    import ingestion.worker as worker
    from ingestion.call_grouping import requeue_grading
    monkeypatch.delenv("DATABASE_URL",raising=False)
    monkeypatch.setattr(db.config,"DATABASE_URL","")
    monkeypatch.setattr(db,"DB_PATH",tmp_path/"grading-backoff.db")
    db.init_db();conn=db.get_connection()
    now="2026-01-01T00:00:00+00:00"
    for i in range(2):
        group=f"retry-{i}"
        conn.execute("""INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
          latest_segment_received_at,expected_segment_count,ready_after,created_at,updated_at)
          VALUES (?,'synthetic','exact','test',?,1,?,?,?)""",(group,now,now,now,now))
        conn.execute("""INSERT INTO IngestedRecordings(ingestion_id,source,remote_path,filename,
          remote_size,remote_modified_at,discovered_at,updated_at,status,transcription_status,
          transcription_text,call_group_id,metadata_json)
          VALUES (?,'synthetic',?,?,1,1,?,?,'grading','completed','Synthetic transcript',?,?)""",
          (i+1,group,group,now,now,group,json.dumps({"audio_duration_seconds":60,"client":"Synthetic"})))
        conn.execute("INSERT INTO CallGroupRecordings VALUES (?,?,1,?)",(group,i+1,now))
    conn.commit()
    calls=[]
    def grade(engine,text,metadata):
        calls.append(metadata['call_group_id'])
        if len(calls)==1:raise TimeoutError("synthetic provider outage")
        return {"score":100,"overall_status":"PASS","criteria":[{"status":"pass"}]}
    monkeypatch.setattr(worker,"QAEngine",lambda:object())
    monkeypatch.setattr(worker,"evaluate_routed_call",grade)
    monkeypatch.setattr(worker,"save_worker_metrics_snapshot",lambda **k:None)
    try:
        first=worker.process_downloaded_batch(limit=1,stage="grading",initialize=False)
        assert first['requeued']==1 and first['groups_failed']==0
        row=conn.execute("SELECT * FROM CallGroups WHERE call_group_id=?",(calls[0],)).fetchone()
        assert row['group_status']=='grade_failed' and row['grading_token'] is None
        assert row['grading_attempts']==0
        assert conn.execute("SELECT COUNT(*) FROM CallEvaluations").fetchone()[0]==0
        assert worker.process_downloaded_batch(limit=1,stage="grading",initialize=False)['groups_graded']==1
        # expected_segment_count=1 must not bypass the provider cooldown.
        assert worker.process_downloaded_batch(limit=1,stage="grading",initialize=False)['groups_graded']==0
        conn.execute("UPDATE CallGroups SET ready_after=? WHERE group_status='grade_failed'",(now,));conn.commit()
        assert worker.process_downloaded_batch(limit=1,stage="grading",initialize=False)['groups_graded']==1
        assert conn.execute("SELECT COUNT(*) FROM CallEvaluations").fetchone()[0]==2
        assert conn.execute("SELECT MAX(grading_attempts) FROM CallGroups").fetchone()[0]==1
        assert not requeue_grading(conn,calls[0],"stale-token",60)
        assert conn.execute("SELECT COUNT(*) FROM CallGroups WHERE group_status='completed'").fetchone()[0]==2
    finally:conn.close()


@pytest.mark.parametrize('status,expected',[(400,False),(401,False),(408,True),(429,True),(500,True),(503,True)])
def test_grading_retry_classification_preserves_permanent_errors(status,expected):
    from openai import APIStatusError
    from ingestion.worker import retryable_grading_error
    response=httpx.Response(status,request=httpx.Request('POST','http://synthetic.invalid'))
    assert retryable_grading_error(APIStatusError('synthetic',response=response,body=None)) is expected
