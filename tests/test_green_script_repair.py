import json

import db
from scripts import repair_green_script_resolution as repair


def test_green_repair_is_bounded_scoped_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "green-repair.db")
    monkeypatch.setattr(repair, "init_db", db.init_db)
    monkeypatch.setattr(repair, "get_connection", db.get_connection)
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    for index in range(5):
        group = f"green-{index}"
        metadata = {
            "source_dialer": "GREEN" if index % 2 else "green",
            "campaign_id": " MOR ", "list_id": 26081706 + index,
            "metadata_sync_complete": True, "agent_name": f"Agent {index}",
        }
        conn.execute(
            """INSERT INTO IngestedRecordings
               (source,remote_path,filename,record_id,call_group_id,remote_size,
                remote_modified_at,status,raw_disposition,canonical_disposition,
                disposition_resolution_status,metadata_json,discovered_at,updated_at)
               VALUES(?,?,?,?,?,1,1,'completed','XFER','TRANSFERRED','RESOLVED',?,?,?)""",
            ("green", f"remote-{index}", f"20260902-00000{index}_555000000{index}.mp3",
             f"recording-{index}", group, json.dumps(metadata), now, now),
        )
        db.save_evaluation(conn, group, {"call_group_id": group}, "transcript", {
            "program": "UNKNOWN_SCRIPT", "selected_calibration": "UNKNOWN_SCRIPT",
            "score": None, "review_required": True,
        })
    # A Blue row with the same list-like value must not be touched.
    conn.execute(
        """INSERT INTO IngestedRecordings
           (source,remote_path,filename,call_group_id,remote_size,remote_modified_at,
            status,raw_disposition,disposition_resolution_status,metadata_json,discovered_at,updated_at)
           VALUES('vicidial_blue','blue','blue.mp3','blue',1,1,'completed','XFER','RESOLVED',?,?,?)""",
        (json.dumps({"source_dialer": "vicidial_blue", "list_id": 26081706}), now, now),
    )
    conn.commit(); conn.close()

    dry = repair.repair(limit=5)
    assert dry["affected"] == 5
    assert dry["repaired"] == 5
    first = repair.repair(limit=10, apply=True)
    second = repair.repair(limit=10, apply=True)
    assert first["repaired"] == 5
    assert second["affected"] == 5
    assert second["repaired"] == 0
    assert second["already_repaired"] == 5

    conn = db.get_connection()
    rows = conn.execute(
        "SELECT metadata_json FROM IngestedRecordings WHERE source='green' ORDER BY ingestion_id"
    ).fetchall()
    assert len(rows) == 5
    for row in rows:
        metadata = json.loads(row["metadata_json"])
        assert metadata["selected_calibration"] == "MAGNOLIA"
        assert metadata["client"] == "Magnolia Bank"
        assert metadata["agent_name"].startswith("Agent ")
    assert conn.execute("SELECT COUNT(*) FROM EvaluationGradeHistory").fetchone()[0] == 5
    conn.close()
