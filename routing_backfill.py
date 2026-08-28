"""Idempotent, auditable backfill for confidently reconstructable routing metadata."""
from __future__ import annotations

import argparse
import json

from calibration_routing import select_calibration
from db import get_connection, init_db, utc_now


def backfill(*, apply: bool = False) -> dict[str, int]:
    init_db()
    conn = get_connection()
    report = {"inspected": 0, "changed": 0, "skipped_unresolved": 0,
              "skipped_unmapped": 0, "skipped_conflict": 0}
    rows = conn.execute(
        """SELECT e.evaluation_id,e.call_uuid,e.calibration_program,e.selected_calibration,
                  e.calibration_selection_method,e.calibration_key,e.calibration_selection_reason,
                  r.raw_disposition,r.disposition_resolution_status,r.metadata_json
           FROM CallEvaluations e
           LEFT JOIN IngestedRecordings r ON r.ingestion_id=(
             SELECT MIN(r2.ingestion_id) FROM IngestedRecordings r2
             WHERE r2.call_group_id=e.call_group_id)
           ORDER BY e.evaluation_id"""
    ).fetchall()
    try:
        for row in rows:
            report["inspected"] += 1
            if row["disposition_resolution_status"] != "RESOLVED" or row["raw_disposition"] != "XFER":
                report["skipped_unresolved"] += 1
                continue
            try:
                metadata = json.loads(row["metadata_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                metadata = {}
            route = select_calibration(metadata)
            selected = route.get("selected_calibration")
            if not selected or route.get("calibration_selection_method") == "UNMAPPED":
                report["skipped_unmapped"] += 1
                continue
            existing = row["selected_calibration"] or row["calibration_program"]
            if existing and str(existing).upper() not in {"UNKNOWN", "UNMAPPED", selected}:
                report["skipped_conflict"] += 1
                continue
            desired = (selected, route["calibration_selection_method"], selected,
                       route.get("calibration_selection_reason"))
            current = (row["selected_calibration"], row["calibration_selection_method"],
                       row["calibration_key"], row["calibration_selection_reason"])
            program_needs_update = str(row["calibration_program"] or "").upper() in {"", "UNKNOWN", "UNMAPPED"}
            if current == desired and not program_needs_update:
                continue
            report["changed"] += 1
            if apply:
                snapshot = {"event": "routing_metadata_backfill", "before": {
                    "selected_calibration": current[0], "calibration_selection_method": current[1],
                    "calibration_key": current[2], "calibration_selection_reason": current[3],
                }, "after": {
                    "selected_calibration": desired[0], "calibration_selection_method": desired[1],
                    "calibration_key": desired[2], "calibration_selection_reason": desired[3],
                }}
                conn.execute(
                    """INSERT INTO EvaluationGradeHistory
                       (evaluation_id,call_uuid,grading_version,snapshot_json,replaced_at)
                       VALUES(?,?,?,?,?)""",
                    (row["evaluation_id"], row["call_uuid"], "routing-metadata-v1",
                     json.dumps(snapshot), utc_now()),
                )
                conn.execute(
                    """UPDATE CallEvaluations SET selected_calibration=?,
                       calibration_selection_method=?,calibration_key=?,
                       calibration_selection_reason=?,
                       calibration_program=CASE WHEN UPPER(COALESCE(calibration_program,''))
                         IN ('','UNKNOWN','UNMAPPED') THEN ? ELSE calibration_program END
                       WHERE evaluation_id=?""",
                    (*desired, selected, row["evaluation_id"]),
                )
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", **backfill(apply=args.apply)}))
