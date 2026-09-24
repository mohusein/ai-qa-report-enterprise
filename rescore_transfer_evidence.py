"""Apply deterministic completed-transfer evidence to stored standard grades."""
from __future__ import annotations

import argparse
import json

from db import get_connection
from engine import standard_transfer_scoring


def rescore_transfer_evidence(evaluation_id: int | None = None) -> dict[str, int]:
    conn = get_connection()
    evaluation_filter = " AND evaluation_id=?" if evaluation_id is not None else ""
    params = (evaluation_id,) if evaluation_id is not None else ()
    rows = conn.execute(
        """SELECT evaluation_id, transcription_text, grading_json
           FROM CallEvaluations
           WHERE transcription_text IS NOT NULL AND transcription_text <> ''"""
        + evaluation_filter + " ORDER BY evaluation_id",
        params,
    ).fetchall()
    stats = {"selected": 0, "updated": 0, "failed": 0}
    try:
        for row in rows:
            try:
                analysis = json.loads(row["grading_json"] or "{}")
                if analysis.get("grading_track") != "standard_transfer":
                    continue
                stats["selected"] += 1
                scoring = standard_transfer_scoring(
                    {"criteria": analysis.get("criteria") or []},
                    bool(analysis.get("transfer_completed")),
                    str(analysis.get("transfer_evidence") or ""),
                    row["transcription_text"],
                )
                analysis.update(scoring)
                conn.execute(
                    """UPDATE CallEvaluations SET qa_score=?, grading_json=?,
                       rubric_version=? WHERE evaluation_id=?""",
                    (scoring["score"], json.dumps(analysis),
                     scoring["rubric_version"], row["evaluation_id"]),
                )
                conn.commit()
                stats["updated"] += 1
                evidence = scoring["criteria"][0].get("evidence") or "none"
                print(
                    f"Rescored {row['evaluation_id']}: {scoring['score']} "
                    f"transfer={evidence}", flush=True,
                )
            except Exception as exc:
                stats["failed"] += 1
                print(f"Failed {row['evaluation_id']}: {str(exc)[:500]}", flush=True)
    finally:
        conn.close()
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evaluation-id", type=int)
    args = parser.parse_args()
    print(json.dumps(rescore_transfer_evidence(args.evaluation_id), indent=2))
