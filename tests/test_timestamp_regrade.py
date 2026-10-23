import json
import pytest

import db
import timestamp_regrade


@pytest.mark.parametrize("transcript", ["Confirmed stored transcript evidence.", ""])
def test_regrade_needs_transcript_text_but_not_timestamps(tmp_path, monkeypatch, transcript):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "optional-times.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    conn.execute("""INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
        latest_segment_received_at,group_status,ready_after,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?)""", ("optional", "test", "test", "test", now, "completed", now, now, now))
    db.save_evaluation(conn, "optional", {"call_group_id": "optional"}, "original", {
        "program": "DEBT", "score": None, "overall_status": "REVIEW_REQUIRED"})
    evaluation_id = conn.execute("SELECT evaluation_id FROM CallEvaluations").fetchone()[0]
    job_id = conn.execute("""INSERT INTO RegradeJobs(grading_version,status,batch_size,created_at,updated_at)
        VALUES(?,?,?,?,?) RETURNING job_id""", ("optional-times-test", "running", 1, now, now)).fetchone()[0]
    conn.execute("INSERT INTO RegradeItems(job_id,evaluation_id,status,updated_at) VALUES(?,?,?,?)",
                 (job_id, evaluation_id, "queued", now))
    conn.commit(); conn.close()
    monkeypatch.setattr(timestamp_regrade, "combined_group_transcript", lambda *_:
                        (transcript, [], {"call_group_id": "optional", "timestamp_segments": []}))
    calls = []
    def evaluate(*_):
        calls.append(True)
        return {"program": "DEBT", "score": 100, "overall_status": "PASS"}
    monkeypatch.setattr(timestamp_regrade, "evaluate_routed_call", evaluate)
    timestamp_regrade.process_regrade_batch(job_id=job_id)
    conn = db.get_connection()
    if transcript:
        assert calls == [True]
        assert conn.execute("SELECT overall_status FROM CallEvaluations").fetchone()[0] == "PASS"
        history = json.loads(conn.execute("SELECT snapshot_json FROM EvaluationGradeHistory").fetchone()[0])
        assert history["overall_status"] == "REVIEW_REQUIRED" and history["transcription_text"] == "original"
    else:
        assert not calls
        assert conn.execute("SELECT count(*) FROM EvaluationGradeHistory").fetchone()[0] == 0
    conn.close()


def test_regrade_job_is_xfer_only_idr_disabled_and_has_no_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "regrade.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    for number, (program, disposition) in enumerate((("DEBT", "XFER"), ("IDR", "XFER"), ("VA", "SALE")), 1):
        group = f"group-{number}"
        conn.execute(
            """INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
               latest_segment_received_at,group_status,ready_after,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""", (group, "test", "test", "test", now, "completed", now, now, now))
        conn.execute(
            """INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,
               remote_modified_at,status,raw_disposition,metadata_json,discovered_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            ("test", f"remote-{number}", f"call-{number}.mp3", group, 1, 1, "completed", disposition,
             json.dumps({"transfer_status": disposition, "source_program": program}), now, now))
        db.save_evaluation(conn, group, {"call_group_id": group}, "transcript", {
            "program": program, "loan_type": program, "score": 90, "overall_status": "PASS",
        })
    conn.commit(); conn.close()
    job = timestamp_regrade.create_regrade_job(batch_size=3)
    conn = db.get_connection()
    items = conn.execute("SELECT evaluation_id FROM RegradeItems WHERE job_id=?", (job["job_id"],)).fetchall()
    assert len(items) == 1
    assert job["eligible_recordings"] == 1
    assert conn.execute("SELECT COUNT(*) FROM RegradeItems WHERE job_id=?", (job["job_id"],)).fetchone()[0] == 1
    conn.close()


def test_debt_only_regrade_uses_new_audit_version(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "debt-regrade.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    for number, program in enumerate(("DEBT", "VA"), 1):
        group = f"debt-scope-{number}"
        conn.execute(
            """INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,
               remote_modified_at,status,raw_disposition,metadata_json,discovered_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            ("test", f"remote-{number}", f"call-{number}.mp3", group, 1, 1, "completed", "XFER",
             json.dumps({"transfer_status": "XFER", "source_program": program}), now, now),
        )
        db.save_evaluation(conn, group, {"call_group_id": group}, "transcript", {
            "program": program, "loan_type": program, "score": 90, "overall_status": "PASS",
        })
    conn.commit(); conn.close()
    job = timestamp_regrade.create_regrade_job(
        batch_size=10, program="DEBT",
    )
    conn = db.get_connection()
    items = conn.execute(
        "SELECT i.new_grading_version,e.calibration_program FROM RegradeItems i "
        "JOIN CallEvaluations e ON e.evaluation_id=i.evaluation_id WHERE i.job_id=?",
        (job["job_id"],),
    ).fetchall()
    conn.close()
    assert [tuple(row) for row in items] == [(timestamp_regrade.DEBT_RANGE_GRADING_VERSION, "DEBT")]

def test_interrupted_regrade_lease_is_resumable(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "resume.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    job_id = conn.execute(
        "INSERT INTO RegradeJobs(grading_version,status,batch_size,created_at,updated_at) VALUES(?,?,?,?,?) RETURNING job_id",
        (timestamp_regrade.GRADING_VERSION, "paused", 1, now, now),
    ).fetchone()[0]
    conn.execute(
        """INSERT INTO RegradeItems(job_id,evaluation_id,status,updated_at)
           VALUES(?,?,?,?)""", (job_id, 999, "processing", "2000-01-01T00:00:00+00:00"))
    conn.commit(); conn.close()
    timestamp_regrade.process_regrade_batch()
    conn = db.get_connection()
    assert conn.execute("SELECT status FROM RegradeItems WHERE job_id=?", (job_id,)).fetchone()[0] == "queued"
    conn.close()
