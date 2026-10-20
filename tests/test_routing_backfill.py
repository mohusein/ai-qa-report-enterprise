import json

import db
import routing_backfill


def test_backfill_updates_only_resolved_xfer_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "routing-backfill.db")
    monkeypatch.setattr(routing_backfill, "init_db", db.init_db)
    monkeypatch.setattr(routing_backfill, "get_connection", db.get_connection)
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    for group, raw, resolution in (("resolved", "XFER", "RESOLVED"), ("unknown", None, "UNRESOLVED")):
        conn.execute("""INSERT INTO IngestedRecordings
            (source,remote_path,filename,call_group_id,remote_size,remote_modified_at,
             raw_disposition,canonical_disposition,disposition_resolution_status,
             metadata_json,discovered_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("vicidial_blue", group, group + ".wav", group, 1, 1, raw,
             "TRANSFERRED" if raw else "DISPOSITION_UNRESOLVED", resolution,
             json.dumps({"source_dialer": "vicidial_blue", "campaign_id": "DEBT"}), now, now))
        db.save_evaluation(conn, group, {"call_group_id": group}, "transcript", {
            "program": "DEBT", "selected_calibration": "DEBT", "score": 90,
        })
    conn.commit(); conn.close()
    first = routing_backfill.backfill(apply=True)
    second = routing_backfill.backfill(apply=True)
    assert first["changed"] == 1
    assert first["skipped_unresolved"] == 1
    assert second["changed"] == 0
    conn = db.get_connection()
    row = conn.execute("SELECT calibration_selection_method FROM CallEvaluations WHERE call_uuid='resolved'").fetchone()
    history = conn.execute("SELECT COUNT(*) n FROM EvaluationGradeHistory").fetchone()["n"]
    conn.close()
    assert row["calibration_selection_method"] == "DIALER_CAMPAIGN"
    assert history == 1
