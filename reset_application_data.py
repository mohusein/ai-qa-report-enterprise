"""Permanently clear QA application data while preserving configuration."""
from pathlib import Path

from config import (BASE_DIR, INGEST_DIR, TRANSCRIPT_DIR)
from db import get_connection, init_db


def _clear_directory(directory: Path) -> int:
    directory = directory.resolve()
    base = BASE_DIR.resolve()
    if directory != base and base not in directory.parents:
        raise RuntimeError(f"Refusing to clear path outside the application: {directory}")
    if not directory.exists():
        return 0

    deleted = 0
    for path in sorted(directory.rglob("*"), reverse=True):
        if path.is_file() or path.is_symlink():
            path.unlink()
            deleted += 1
        elif path.is_dir():
            path.rmdir()
    return deleted


def reset_application_data() -> dict[str, int]:
    init_db()
    conn = get_connection()
    try:
        counts = {}
        for table in (
            "NonIDRScriptEvaluations", "EvaluationReviews", "CallEvaluations",
            "CallGroupRecordings", "CallGroups", "IngestedRecordings",
        ):
            counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        conn.execute("DELETE FROM NonIDRScriptEvaluations")
        conn.execute("DELETE FROM EvaluationReviews")
        conn.execute("DELETE FROM CallEvaluations")
        conn.execute("DELETE FROM CallGroupRecordings")
        conn.execute("DELETE FROM CallGroups")
        conn.execute("DELETE FROM IngestedRecordings")
        if conn.backend == "sqlite":
            conn.execute(
                """DELETE FROM sqlite_sequence
                   WHERE name IN ('NonIDRScriptEvaluations','EvaluationReviews',
                                  'CallEvaluations','IngestedRecordings')"""
            )
        conn.commit()
    finally:
        conn.close()

    counts["audio_files"] = _clear_directory(INGEST_DIR)
    counts["transcript_files"] = _clear_directory(TRANSCRIPT_DIR)
    return counts


if __name__ == "__main__":
    for item, count in reset_application_data().items():
        print(f"Deleted {item}: {count}")
