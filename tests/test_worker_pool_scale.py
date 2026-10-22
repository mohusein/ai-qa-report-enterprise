"""Synthetic providers only: no dialer, transcription, or grading network calls."""
import json
import os
import threading
import time
from queue import Queue, Empty

import ingestion_worker as runner


def test_transient_errors_and_regrade_errors_do_not_kill_worker(monkeypatch, capsys):
    stop = threading.Event()
    calls = []
    def batch(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise ConnectionError("private provider message")
        return {"selected": 1}
    def regrade(**kwargs):
        if len(calls) == 2:
            stop.set()
        raise RuntimeError("private regrade error")
    monkeypatch.setattr(runner, "process_downloaded_batch", batch)
    monkeypatch.setattr(runner, "process_regrade_batch", regrade)
    monkeypatch.setattr(runner, "INGESTION_WORKER_POLL_SECONDS", 0)
    runner.run_continuous_worker(1, "all", stop)
    assert len(calls) == 2
    assert all(call == dict(limit=1, stage="all", initialize=False) for call in calls)
    output = capsys.readouterr().out
    assert "worker_cycle_failed" in output
    assert "private" not in output


def test_independent_pools_drain_5000_calls_while_transcriber_is_blocked(monkeypatch):
    stop, blocked, release, grading_progress = [threading.Event() for _ in range(4)]
    queues = {name: Queue() for name in ("transcription", "grading")}
    for number in range(5000):
        queues["transcription"].put(number)
        queues["grading"].put(number)
    seen = {name: set() for name in queues}
    active = {name: 0 for name in queues}
    peak = dict(active)
    lock = threading.Lock()
    errors = []
    init_calls = []
    def batch(*, limit, stage, initialize):
        assert limit == 1 and initialize is False
        if stage == "backup":
            return {"selected": 0}
        try:
            item = queues[stage].get_nowait()
        except Empty:
            return {"selected": 0}
        with lock:
            active[stage] += 1
            peak[stage] = max(peak[stage], active[stage])
        try:
            if stage == "transcription" and item == 0:
                blocked.set()
                assert release.wait(15)
            if stage == "grading":
                grading_progress.set()
            time.sleep(0.0001)
            with lock:
                assert item not in seen[stage]
                seen[stage].add(item)
                if all(len(items) == 5000 for items in seen.values()):
                    stop.set()
            return {"selected": int(stage == "transcription"), "groups_graded": int(stage == "grading")}
        finally:
            with lock:
                active[stage] -= 1
    monkeypatch.setattr(runner, "DATABASE_URL", "postgresql://synthetic")
    monkeypatch.setattr(runner, "init_db", lambda: init_calls.append(1))
    monkeypatch.setattr(runner, "INGESTION_WORKER_CONCURRENCY", 3)
    monkeypatch.setattr(runner, "INGESTION_GRADING_CONCURRENCY", 4)
    monkeypatch.setattr(runner, "INGESTION_WORKER_POLL_SECONDS", 0)
    monkeypatch.setattr(runner, "process_downloaded_batch", batch)
    monkeypatch.setattr(runner, "process_regrade_batch", lambda **_: {"selected": 0})
    def run():
        try:
            runner.run_worker_pool(stop)
        except BaseException as exc:
            errors.append(exc)
    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert blocked.wait(5)
        assert grading_progress.wait(5), "grading was starved by transcription"
        release.set()
        thread.join(30)
        assert not thread.is_alive()
        assert not errors
        assert init_calls == [1]
        assert all(len(items) == 5000 for items in seen.values())
        assert 1 < peak["transcription"] <= 3
        assert 1 < peak["grading"] <= 4
    finally:
        release.set()
        stop.set()
        thread.join(10)


def test_durable_grading_drains_2000_groups_without_duplicate_evaluations(tmp_path, monkeypatch):
    import db
    import ingestion.worker as worker
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "scale.db")
    postgres_url = os.getenv("QA_SCALE_POSTGRES_URL", "")
    if postgres_url:
        from urllib.parse import urlparse
        parsed = urlparse(postgres_url)
        assert parsed.hostname in {"qa-scale-postgres", "127.0.0.1", "localhost"}
        assert parsed.path == "/qa_scale_test", "Load tests require a disposable database"
        monkeypatch.setenv("DATABASE_URL", postgres_url)
        monkeypatch.setattr(db.config, "DATABASE_URL", postgres_url)
    db.init_db()
    conn = db.get_connection()
    now = "2026-10-01T00:00:00+00:00"
    for number in range(2000):
        group = f"synthetic-{number}"
        conn.execute("""INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
            latest_segment_received_at,expected_segment_count,ready_after,created_at,updated_at)
            VALUES (?,'synthetic','exact','scale test',?,1,?,?,?)""", (group, now, now, now, now))
        conn.execute("""INSERT INTO IngestedRecordings(ingestion_id,source,remote_path,filename,
            remote_size,remote_modified_at,discovered_at,updated_at,status,transcription_status,
            transcription_text,call_group_id,metadata_json)
            VALUES (?,'synthetic',?,?,1,1,?,?,'grading','completed','Synthetic test transcript',?,?)""",
            (number + 1, group, group, now, now, group, json.dumps({"client":"Synthetic", "audio_duration_seconds":60})))
        conn.execute("INSERT INTO CallGroupRecordings VALUES (?,?,1,?)", (group, number + 1, now))
    conn.commit()
    monkeypatch.setattr(worker, "QAEngine", lambda: object())
    monkeypatch.setattr(worker, "evaluate_routed_call", lambda *args: {"score":100,"overall_status":"PASS","criteria":[{"status":"pass"}]})
    monkeypatch.setattr(worker, "backup_pending_recordings", lambda *args, **kwargs: {"selected":0,"backed_up":0,"failed":0})
    monkeypatch.setattr(worker, "save_worker_metrics_snapshot", lambda **kwargs: None)
    total = 0
    try:
        for _ in range(41):
            stats = worker.process_downloaded_batch(limit=50, stage="grading", initialize=False)
            assert stats["selected"] == 0
            assert stats["groups_failed"] == 0
            total += stats["groups_graded"]
        assert total == 2000
        assert conn.execute("SELECT COUNT(*) FROM CallEvaluations").fetchone()[0] == 2000
        assert conn.execute("SELECT COUNT(*) FROM CallGroups WHERE group_status='completed'").fetchone()[0] == 2000
        assert conn.execute("SELECT COUNT(*) FROM CallGroups WHERE grading_token IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT MAX(grading_attempts) FROM CallGroups").fetchone()[0] == 1
    finally:
        conn.close()


def test_ingestion_resumes_past_500_across_bounded_sync_runs(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    import db
    import ingestion.vicidial_connector as module
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ingestion-scale.db")
    monkeypatch.setattr(module, "INGEST_DIR", tmp_path / "audio")
    monkeypatch.setattr(module.config, "ENABLE_VICIDIAL_FTP_RECORDINGS", False)
    db.init_db()
    monkeypatch.setattr(module, "init_db", lambda: None)
    connector = module.VicidialRecordingConnector(source_name="synthetic", max_downloads=100)
    class Source:
        def close(self):
            pass
    monkeypatch.setattr(connector, "connect_source", Source)
    records = [module.VicidialRecording(recording_id=str(number), filename=f"{number}.mp3",
        location=f"http://synthetic.invalid/{number}.mp3", start_time=datetime(2026,10,1,tzinfo=timezone.utc),
        length_in_sec=60, lead_id=str(number), agent_username="synthetic", vicidial_id=f"call-{number}",
        raw_disposition="XFER", transfer_status="XFER", qa_disposition_eligible=True) for number in range(1200)]
    monkeypatch.setattr(connector, "discover", lambda _: records)
    downloaded = []
    def download(location, destination):
        downloaded.append(location)
        destination.write_bytes(("synthetic fixture " + location).encode())
        return destination.stat().st_size
    monkeypatch.setattr(connector, "_download", download)
    for _ in range(12):
        stats = connector.sync_once()
        assert stats["downloaded"] == 100
        assert stats["failed"] == 0
    assert connector.sync_once()["downloaded"] == 0
    assert len(downloaded) == len(set(downloaded)) == 1200
    conn = db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM IngestedRecordings WHERE status='queued'").fetchone()[0] == 1200
    finally:
        conn.close()


def test_transcription_stage_never_claims_grading_or_runs_backups(tmp_path, monkeypatch):
    import db
    import ingestion.worker as worker
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db.config, "DATABASE_URL", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "stages.db")
    db.init_db()
    def forbidden(*args, **kwargs):
        raise AssertionError("wrong stage performed work")
    monkeypatch.setattr(worker, "claim_ready_groups", forbidden)
    monkeypatch.setattr(worker, "backup_pending_recordings", forbidden)
    monkeypatch.setattr(worker, "init_db", forbidden)
    monkeypatch.setattr(worker, "save_worker_metrics_snapshot", lambda **_: None)
    stats = worker.process_downloaded_batch(stage="transcription", initialize=False)
    assert stats["groups_graded"] == stats["backups_selected"] == 0


def test_sqlite_pool_remains_serial_and_initializes_once(monkeypatch):
    stop = threading.Event()
    seen, initialized = [], []
    monkeypatch.setattr(runner, "DATABASE_URL", "")
    monkeypatch.setattr(runner, "init_db", lambda: initialized.append(1))
    def loop(number, stage, event):
        seen.append((number,stage))
        event.set()
    monkeypatch.setattr(runner, "run_continuous_worker", loop)
    runner.run_worker_pool(stop)
    assert seen == [(1,"all")]
    assert initialized == [1]
