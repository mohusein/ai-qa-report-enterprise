"""Bounded, idempotent repair for Green script resolution; dry-run by default."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from calibration_routing import canonical_source, log_resolution, select_calibration
from client_resolution import resolve_client
from db import get_connection, init_db, utc_now


REPAIR_VERSION = "green-script-resolution-v1"


def _metadata(value) -> dict:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _is_unknown(row, metadata: dict) -> bool:
    selected = str(row.get("selected_calibration") or "").strip().upper()
    program = str(row.get("calibration_program") or "").strip().upper()
    status = str(metadata.get("script_resolution_status") or "").strip().upper()
    unknown = {"UNKNOWN", "UNKNOWN_SCRIPT", "UNMAPPED"}
    if row.get("evaluation_id"):
        return selected in unknown or program in unknown or (not selected and not program)
    return status == "PENDING_SCRIPT_RESOLUTION" or not metadata.get("selected_calibration")


def repair(*, limit: int = 100, apply: bool = False, regrade: bool = False) -> dict:
    init_db()
    conn = get_connection()
    report = {
        "inspected": 0, "affected": 0, "repaired": 0, "predicted_regrade": 0,
        "regraded": 0,
        "already_repaired": 0, "unresolved": 0, "excluded_non_xfer": 0,
    }
    rows = conn.execute(
        """SELECT r.ingestion_id,r.call_group_id,r.source,r.record_id,r.filename,
                  r.agent_username,r.lead_id,r.raw_disposition,r.disposition_resolution_status,
                  r.metadata_json,e.evaluation_id,e.call_uuid,e.calibration_program,
                  e.selected_calibration,e.calibration_selection_method,e.grading_json
           FROM IngestedRecordings r
           LEFT JOIN CallEvaluations e ON e.call_group_id=r.call_group_id
           WHERE LOWER(r.source) IN (?,?,?)
              OR LOWER(r.metadata_json) LIKE ?
              OR LOWER(r.metadata_json) LIKE ?
           ORDER BY r.ingestion_id LIMIT ?""",
        ("green", "vicidial_green", "green_vicidial", "%vicidial_green%",
         "%\"source_color\": \"green\"%", max(1, min(int(limit), 1000))),
    ).fetchall()
    regrade_ids: set[int] = set()
    try:
        for raw_row in rows:
            row = dict(raw_row)
            report["inspected"] += 1
            metadata = _metadata(row.get("metadata_json"))
            if canonical_source(metadata.get("source_dialer") or row.get("source")) != "vicidial_green":
                continue
            if not _is_unknown(row, metadata):
                continue
            report["affected"] += 1
            metadata["source_dialer"] = "vicidial_green"
            metadata["vicidial_system"] = "vicidial_green"
            metadata["dialer_source"] = "vicidial_green"
            route = select_calibration(metadata)
            log_resolution({**metadata, "recording_id": row.get("record_id")}, route)
            if not route.get("selected_calibration"):
                report["unresolved"] += 1
                continue
            if row.get("raw_disposition") != "XFER" or row.get("disposition_resolution_status") != "RESOLVED":
                report["excluded_non_xfer"] += 1
                continue
            if row.get("evaluation_id"):
                regrade_ids.add(int(row["evaluation_id"]))
            already_metadata_resolved = (
                metadata.get("script_resolution_status") == "resolved"
                and metadata.get("selected_calibration") == route.get("selected_calibration")
            )
            metadata.update(route)
            client, method = resolve_client(metadata)
            metadata["client"] = client
            metadata["client_resolution_method"] = method
            if not already_metadata_resolved:
                report["repaired"] += 1
            if not apply:
                continue
            conn.execute(
                "UPDATE IngestedRecordings SET metadata_json=?,updated_at=? WHERE ingestion_id=?",
                (json.dumps(metadata), utc_now(), row["ingestion_id"]),
            )
            conn.execute(
                """UPDATE CallGroups SET group_status='accumulating',last_error=NULL,
                   ready_after=?,updated_at=? WHERE call_group_id=?
                   AND group_status='pending_script_resolution'""",
                (utc_now(), utc_now(), row.get("call_group_id")),
            )
            if row.get("evaluation_id"):
                exists = conn.execute(
                    "SELECT 1 FROM EvaluationGradeHistory WHERE evaluation_id=? AND grading_version=? LIMIT 1",
                    (row["evaluation_id"], REPAIR_VERSION),
                ).fetchone()
                if exists:
                    report["already_repaired"] += 1
                else:
                    snapshot = {key: row.get(key) for key in (
                        "evaluation_id", "call_uuid", "calibration_program",
                        "selected_calibration", "calibration_selection_method", "grading_json",
                    )}
                    conn.execute(
                        """INSERT INTO EvaluationGradeHistory
                           (evaluation_id,call_uuid,grading_version,snapshot_json,replaced_at)
                           VALUES(?,?,?,?,?)""",
                        (row["evaluation_id"], row["call_uuid"], REPAIR_VERSION,
                         json.dumps(snapshot, default=str), utc_now()),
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

    report["predicted_regrade"] = len(regrade_ids)
    if apply and regrade:
        from regrade_reports import regrade_reports
        for evaluation_id in sorted(regrade_ids):
            outcome = regrade_reports(include_reviewed=True, evaluation_id=evaluation_id)
            report["regraded"] += outcome.get("completed", 0)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--regrade", action="store_true")
    args = parser.parse_args()
    if args.regrade and not args.apply:
        parser.error("--regrade requires --apply")
    print(json.dumps(repair(limit=args.limit, apply=args.apply, regrade=args.regrade)))
