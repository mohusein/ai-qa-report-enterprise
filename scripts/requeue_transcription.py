"""Safely requeue existing audio for transcription and grading (dry-run by default)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import get_connection


def select_rows(*, date_from=None, date_to=None, dialer=None, campaign=None, status=None, limit=10):
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM IngestedRecordings ORDER BY ingestion_id").fetchall()
        selected = []
        for row in rows:
            metadata = json.loads(row["metadata_json"] or "{}")
            started = str(row["call_started_at"] or metadata.get("call_started_at") or "")[:10]
            if date_from and started < date_from: continue
            if date_to and started > date_to: continue
            if dialer and str(row["source"] or "").casefold() != dialer.casefold(): continue
            if campaign and str(metadata.get("campaign_id") or "").casefold() != campaign.casefold(): continue
            if status and str(row["status"] or "").casefold() != status.casefold(): continue
            if not row["local_path"] or not Path(row["local_path"]).is_file(): continue
            selected.append(row)
            if len(selected) >= limit: break
        return conn, selected
    except Exception:
        conn.close()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="date_from")
    parser.add_argument("--to", dest="date_to")
    parser.add_argument("--dialer")
    parser.add_argument("--campaign")
    parser.add_argument("--status")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--execute", action="store_true", help="Apply changes; otherwise dry-run")
    args = parser.parse_args()
    conn, rows = select_rows(date_from=args.date_from, date_to=args.date_to,
                             dialer=args.dialer, campaign=args.campaign,
                             status=args.status, limit=max(1, min(args.limit, 100)))
    try:
        ids = [row["ingestion_id"] for row in rows]
        print(json.dumps({"dry_run": not args.execute, "selected": len(ids), "ingestion_ids": ids}))
        if args.execute:
            for row in rows:
                metadata = json.loads(row["metadata_json"] or "{}")
                metadata["retranscription_requested"] = True
                metadata["previous_transcript_preserved_in_grade_history"] = True
                conn.execute("UPDATE IngestedRecordings SET status='queued', transcription_status=NULL, "
                             "last_error=NULL, metadata_json=? WHERE ingestion_id=?",
                             (json.dumps(metadata), row["ingestion_id"]))
                if row["call_group_id"]:
                    conn.execute("UPDATE CallGroups SET group_status='accumulating', last_error=NULL WHERE call_group_id=?",
                                 (row["call_group_id"],))
            conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
