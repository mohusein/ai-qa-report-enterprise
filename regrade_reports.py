"""Re-evaluate stored, unreviewed transcripts with the current rubric."""
from __future__ import annotations

import argparse
import json

from db import get_connection, init_db, save_evaluation
from engine import QAEngine
from ingestion.call_grouping import combined_group_transcript
from ingestion.worker import evaluate_routed_call, two_agent_not_applicable_result


def regrade_reports(
    include_reviewed: bool = False,
    evaluation_id: int | None = None,
) -> dict[str, int]:
    from calibration_routing import select_calibration
    from evidence_timestamps import normalize_segments

    init_db()
    conn = get_connection()

    stats = {
        "selected": 0,
        "completed": 0,
        "skipped": 0,
        "failed": 0,
    }
    engine = None

    try:
        review_filter = (
            ""
            if include_reviewed
            else "AND review_status IN ('pending', 'needs_review')"
        )
        evaluation_filter = (
            "AND evaluation_id=?"
            if evaluation_id is not None
            else ""
        )
        parameters = (
            (evaluation_id,)
            if evaluation_id is not None
            else ()
        )

        rows = conn.execute(
            f"""
            SELECT *
            FROM CallEvaluations
            WHERE transcription_text IS NOT NULL
              AND transcription_text <> ''
              {review_filter}
              {evaluation_filter}
            ORDER BY evaluation_id
            """,
            parameters,
        ).fetchall()

        stats["selected"] = len(rows)

        for saved_row in rows:
            row = dict(saved_row)
            current_id = row["evaluation_id"]

            try:
                group_id = row.get("call_group_id")

                if not group_id:
                    stats["skipped"] += 1
                    print(
                        f"Skipped {current_id}: no recording group "
                        "available to recover timestamp evidence.",
                        flush=True,
                    )
                    continue

                metadata = {
                    "call_group_id": group_id,
                    "agent_name": row.get("agent_name"),
                    "agent_id": row.get("agent_id"),
                    "lead_phone": row.get("lead_phone"),
                    "call_date": row.get("call_date"),
                    "duration": row.get("duration_seconds"),
                    "hangup": row.get("hangup_source"),
                    "transfer_ext": row.get("transfer_destination"),
                }

                for key in (
                    "source_dialer",
                    "campaign_id",
                    "list_id",
                    "recording_id",
                    "disposition",
                    "audio_format",
                    "audio_duration_seconds",
                    "audio_validation_status",
                ):
                    value = row.get(key)
                    if value not in (None, ""):
                        metadata[key] = value

                transcript, recordings, group_metadata = (
                    combined_group_transcript(conn, group_id)
                )
                metadata.update(group_metadata)

                if (
                    not recordings
                    or not transcript.strip()
                    or metadata.get("transcript_status") != "completed"
                ):
                    stats["skipped"] += 1
                    print(
                        f"Skipped {current_id}: group transcript "
                        "is missing or incomplete.",
                        flush=True,
                    )
                    continue

                duration: float | None = metadata.get(
                    "combined_timeline_seconds",
                    metadata.get("audio_duration_seconds"),
                )

                segments = normalize_segments(
                    metadata.get("timestamp_segments") or [],
                    duration,
                )

                if (
                    not segments
                    or metadata.get("transcript_segment_text_missing")
                ):
                    stats["skipped"] += 1
                    print(
                        f"Skipped {current_id}: usable timestamp "
                        "evidence is missing.",
                        flush=True,
                    )
                    continue

                route = select_calibration(metadata, transcript)

                if not route.get("selected_calibration"):
                    stats["skipped"] += 1
                    print(
                        f"Skipped {current_id}: "
                        f"{route.get('calibration_selection_reason')}",
                        flush=True,
                    )
                    continue

                if engine is None:
                    engine = QAEngine()

                # A two-agent handoff alone does not make the
                # entire customer conversation non-gradable.
                analysis = evaluate_routed_call(
                    engine,
                    transcript,
                    metadata,
                )

                # Preserve routing details in the saved result.
                for key in route:
                    if key in metadata:
                        analysis.setdefault(key, metadata[key])

                save_evaluation(
                    conn,
                    row["call_uuid"],
                    metadata,
                    transcript,
                    analysis,
                )

                conn.execute(
                    """
                    UPDATE CallEvaluations
                    SET review_status=?, reviewed_by=?, reviewed_at=?
                    WHERE evaluation_id=?
                    """,
                    (
                        row.get("review_status"),
                        row.get("reviewed_by"),
                        row.get("reviewed_at"),
                        current_id,
                    ),
                )
                conn.commit()

                stats["completed"] += 1
                print(
                    f"Regraded {current_id}: "
                    f"program={analysis.get('program')}, "
                    f"score={analysis.get('score')}, "
                    f"status={analysis.get('overall_status')}",
                    flush=True,
                )

            except Exception as exc:
                conn.rollback()
                stats["failed"] += 1
                print(
                    f"Failed {current_id}: "
                    f"{type(exc).__name__}: {str(exc)[:500]}",
                    flush=True,
                )

    finally:
        conn.close()

    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Include approved/reviewed calls")
    parser.add_argument("--evaluation-id", type=int, help="Regrade only one saved evaluation")
    args = parser.parse_args()
    print(json.dumps(regrade_reports(
        include_reviewed=args.all, evaluation_id=args.evaluation_id,
    ), indent=2))
