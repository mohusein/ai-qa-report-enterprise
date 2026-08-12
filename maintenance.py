"""Retention cleanup for locally downloaded audio files."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import FAILED_AUDIO_RETENTION_DAYS, INGEST_DIR, LOCAL_AUDIO_RETENTION_DAYS
from db import get_connection, init_db, utc_now


def _inside_ingest_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to(INGEST_DIR.resolve())
        return True
    except ValueError:
        return False


def cleanup_local_audio(apply: bool = False) -> dict:
    init_db()
    conn = get_connection()
    completed_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=LOCAL_AUDIO_RETENTION_DAYS)
    ).isoformat()
    failed_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=FAILED_AUDIO_RETENTION_DAYS)
    ).isoformat()
    rows = conn.execute(
        """SELECT ingestion_id, local_path, status FROM IngestedRecordings
           WHERE local_path IS NOT NULL AND (
             (status='completed' AND updated_at < ?) OR
             (status IN ('failed','download_failed','process_failed') AND updated_at < ?)
           )""",
        (completed_cutoff, failed_cutoff),
    ).fetchall()
    stats = {"eligible": len(rows), "deleted": 0, "missing": 0, "unsafe_skipped": 0}
    try:
        for row in rows:
            path = Path(row["local_path"])
            if not _inside_ingest_dir(path):
                stats["unsafe_skipped"] += 1
                continue
            if not path.exists():
                stats["missing"] += 1
            elif apply:
                path.unlink()
                stats["deleted"] += 1
            if apply:
                conn.execute(
                    "UPDATE IngestedRecordings SET local_path=NULL, updated_at=? WHERE ingestion_id=?",
                    (utc_now(), row["ingestion_id"]),
                )
        if apply:
            conn.commit()
    finally:
        conn.close()
    stats["dry_run"] = not apply
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Apply local audio retention rules.")
    parser.add_argument("--apply", action="store_true", help="Delete eligible files")
    args = parser.parse_args()
    print(cleanup_local_audio(apply=args.apply))
