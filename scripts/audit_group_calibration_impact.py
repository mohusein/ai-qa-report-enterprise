"""Read-only calibration impact audit; emits IDs and routing facts, never transcripts.

Run from the application environment: python scripts/audit_group_calibration_impact.py
The audit compares today's stored evaluation with routing before/after restoring
authoritative metadata. It cannot prove what metadata existed at original grading.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from calibration_routing import select_calibration
from db import get_connection
from ingestion.call_grouping import combined_group_transcript


EVIDENCE_KEYS = (
    "client", "client_name", "primary_client_name", "campaign_name",
    "src", "script_src", "script_type", "source_id", "vendor_lead_code",
    "metadata_sync_complete",
)


class MetadataRows:
    """Replay grouping using metadata-only rows without touching database state."""

    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=()):
        if not sql.lstrip().upper().startswith("SELECT"):
            raise RuntimeError("Grouping attempted a write during read-only audit")
        return self

    def fetchall(self):
        return self.rows


def audit(conn):
    evaluations = [dict(row) for row in conn.execute("""
        SELECT evaluation_id, call_group_id, selected_calibration,
               calibration_selection_method, overall_status
        FROM CallEvaluations ORDER BY evaluation_id
    """).fetchall()]
    # Match grouping's segment ordering. Exclude audio paths, identities and text.
    records = conn.execute("""
        SELECT m.call_group_id, r.ingestion_id, r.record_id, r.metadata_json,
               r.transcription_status, r.segment_number, m.segment_order,
               r.call_started_at, r.call_ended_at
        FROM CallGroupRecordings m JOIN IngestedRecordings r
          ON r.ingestion_id=m.ingestion_id
        ORDER BY m.call_group_id,
          CASE WHEN COALESCE(m.segment_order,r.segment_number) IS NULL THEN 1 ELSE 0 END,
          COALESCE(m.segment_order,r.segment_number),
          CASE WHEN r.call_started_at IS NULL THEN 1 ELSE 0 END,
          r.call_started_at, r.ingestion_id
    """).fetchall()
    groups = defaultdict(list)
    for row in records:
        item = defaultdict(lambda: None, dict(row))
        # Routing does not use transcript contents; keep replay strictly metadata-only.
        item.update(transcription_text="", transcription_segments_json="[]")
        routing_metadata = json.loads(item["metadata_json"] or "{}")
        # Historical multipart recordings can lack decoded durations. Routing
        # ignores timing, so give the text-free replay a synthetic one-second
        # timeline rather than skipping these evaluations from the count.
        routing_metadata["audio_duration_seconds"] = 1
        item["metadata_json"] = json.dumps(routing_metadata)
        groups[item["call_group_id"]].append(item)

    affected, conflicts, other_changes = [], [], []
    skipped = 0
    for evaluation in evaluations:
        rows = groups.get(evaluation["call_group_id"])
        if not rows:
            skipped += 1
            continue
        _, _, before = combined_group_transcript(MetadataRows(rows), evaluation["call_group_id"])
        after = dict(before)
        metadata = [json.loads(row["metadata_json"] or "{}") for row in rows]
        for key in EVIDENCE_KEYS:
            value = next((m.get(key) for m in metadata if m.get(key) not in (None, "")), None)
            if value not in (None, ""):
                after[key] = value
        old_route, new_route = select_calibration(before), select_calibration(after)
        old, new = old_route["selected_calibration"], new_route["selected_calibration"]
        if old == new:
            continue
        record = {
            **evaluation, "group_route_before": old, "group_route_after": new,
            "routing_method_after": new_route["calibration_selection_method"],
            "recording_ids": [row["record_id"] for row in rows],
        }
        # A group with incompatible segment routes needs separate human review.
        segment_routes = {select_calibration(m)["selected_calibration"] for m in metadata}
        segment_routes.discard(None)
        if len(segment_routes) > 1:
            conflicts.append(record)
        elif new and evaluation["selected_calibration"] != new:
            affected.append(record)
        else:
            other_changes.append(record)
    return {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True, "evaluations_scanned": len(evaluations),
        "evaluations_without_group_recordings": skipped,
        "affected_count": len(affected),
        "other_affected_excluding_7605": sum(r["evaluation_id"] != 7605 for r in affected),
        "by_target_calibration": dict(Counter(r["group_route_after"] for r in affected)),
        "conflicting_group_count": len(conflicts),
        "routing_changes_with_saved_target_already_correct": len(other_changes),
        "affected": affected, "conflicting_groups": conflicts,
        "limitation": "Current metadata replay; historical metadata availability is not reconstructed.",
    }


if __name__ == "__main__":
    conn = get_connection()
    try:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        print(json.dumps(audit(conn), default=str))
    finally:
        conn.rollback()
        conn.close()
