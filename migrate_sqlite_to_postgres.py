"""One-time, guarded migration from the local QA SQLite file to PostgreSQL."""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

import psycopg

from db import POSTGRES_SCHEMA


TABLES = (
    "Agents",
    "CallGroups",
    "IngestedRecordings",
    "CallEvaluations",
    "CallGroupRecordings",
    "EvaluationReviews",
    "NonIDRScriptEvaluations",
)
SEQUENCES = {
    "CallEvaluations": "evaluation_id",
    "IngestedRecordings": "ingestion_id",
    "EvaluationReviews": "review_id",
    "NonIDRScriptEvaluations": "non_idr_evaluation_id",
}


def migrate(sqlite_path: Path, database_url: str) -> dict[str, int]:
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")
    if not database_url.startswith(("postgresql://", "postgres://")):
        raise ValueError("A PostgreSQL DATABASE_URL is required.")

    source = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    target = psycopg.connect(database_url)
    copied: dict[str, int] = {}
    try:
        with target.cursor() as cursor:
            cursor.execute(POSTGRES_SCHEMA)
            target.commit()
            existing = sum(
                cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in TABLES
            )
            if existing:
                raise RuntimeError(
                    "PostgreSQL target is not empty; migration stopped without copying."
                )

            for table in TABLES:
                source_columns = [
                    row[1] for row in source.execute(f"PRAGMA table_info({table})")
                ]
                cursor.execute(
                    """SELECT column_name FROM information_schema.columns
                       WHERE table_schema='public' AND table_name=%s
                       ORDER BY ordinal_position""",
                    (table.casefold(),),
                )
                target_columns = {row[0] for row in cursor.fetchall()}
                columns = [name for name in source_columns if name.casefold() in target_columns]
                rows = source.execute(
                    f"SELECT {', '.join(columns)} FROM {table}"
                ).fetchall()
                if rows:
                    placeholders = ", ".join(["%s"] * len(columns))
                    cursor.executemany(
                        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                        [tuple(row[name] for name in columns) for row in rows],
                    )
                copied[table] = len(rows)

            for table, column in SEQUENCES.items():
                cursor.execute(
                    "SELECT setval(pg_get_serial_sequence(%s, %s), "
                    f"COALESCE(MAX({column}), 1), MAX({column}) IS NOT NULL) FROM {table}",
                    (table.casefold(), column),
                )
        target.commit()
        return copied
    except Exception:
        target.rollback()
        raise
    finally:
        source.close()
        target.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", type=Path, default=Path("qa_reports.db"))
    args = parser.parse_args()
    url = os.getenv("DATABASE_URL", "")
    for table, count in migrate(args.sqlite, url).items():
        print(f"{table}: {count}")
