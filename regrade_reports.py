"""Re-evaluate stored, unreviewed transcripts with the current rubric."""
from __future__ import annotations

import argparse
import json
import math
import threading
import traceback
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from db import get_connection, init_db, save_evaluation, utc_now
from engine import QAEngine
from ingestion.call_grouping import combined_group_transcript
from ingestion.worker import evaluate_routed_call, two_agent_not_applicable_result


def claim_regrade(
    conn: Any,
    group_id: str,
    stale_minutes: int,
) -> str | None:
    """Claim a group unless another regrade has a current lease."""
    if stale_minutes <= 0:
        raise ValueError("stale_minutes must be positive")

    now: datetime = datetime.now(timezone.utc)
    cutoff: str = (
        now - timedelta(minutes=stale_minutes)
    ).isoformat()
    claim_token: str = uuid4().hex

    try:
        cursor = conn.execute(
            """INSERT INTO RegradeClaims
               (call_group_id, claim_token, heartbeat_at)
               VALUES (?, ?, ?)
               ON CONFLICT(call_group_id) DO UPDATE SET
                   claim_token=excluded.claim_token,
                   heartbeat_at=excluded.heartbeat_at
               WHERE RegradeClaims.heartbeat_at < ?""",
            (
                group_id,
                claim_token,
                now.isoformat(),
                cutoff,
            ),
        )

        is_claimed: bool = cursor.rowcount == 1
        conn.commit()

        if is_claimed:
            return claim_token

        return None

    except Exception:
        conn.rollback()
        raise


def release_regrade(
    conn: Any,
    group_id: str,
    claim_token: str,
) -> None:
    """Release only the claim belonging to this regrade."""
    try:
        conn.execute(
            """DELETE FROM RegradeClaims
               WHERE call_group_id=? AND claim_token=?""",
            (group_id, claim_token),
        )
        conn.commit()

    except Exception:
        conn.rollback()
        raise

class RegradeHeartbeat:
    def __init__(
        self,
        group_id: str,
        claim_token: str,
        interval_seconds: float,
    ) -> None:
        self.group_id: str = group_id
        self.claim_token: str = claim_token
        self.interval_seconds: float = interval_seconds
        self.is_ownership_lost: threading.Event = threading.Event()
        self._stop_event: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None

    def _refresh(self) -> bool:
        heartbeat_conn: Any = get_connection()

        try:
            cursor = heartbeat_conn.execute(
                """UPDATE RegradeClaims
                   SET heartbeat_at=?
                   WHERE call_group_id=? AND claim_token=?""",
                (
                    utc_now(),
                    self.group_id,
                    self.claim_token,
                ),
            )

            is_refreshed: bool = cursor.rowcount == 1
            heartbeat_conn.commit()
            return is_refreshed

        except Exception:
            heartbeat_conn.rollback()
            raise

        finally:
            heartbeat_conn.close()

    def _run(self) -> None:
        is_active: bool = True

        while (
            is_active
            and not self._stop_event.wait(self.interval_seconds)
        ):
            try:
                is_active = self._refresh()
            except Exception:
                traceback.print_exc()
                is_active = False

            if not is_active:
                self.is_ownership_lost.set()

    def start(self) -> None:
        if not self._refresh():
            self.is_ownership_lost.set()
            raise RuntimeError("Regrade ownership expired")

        self._thread = threading.Thread(
            target=self._run,
            name="qa-regrade-heartbeat",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

        if self._thread is not None:
            self._thread.join()

def regrade_reports(
    include_reviewed: bool = False,
    evaluation_id: int | None = None,
) -> dict[str, int]:
    from calibration_routing import select_calibration
    from evidence_timestamps import normalize_segments

    if evaluation_id is not None:
        is_evaluation_id_valid: bool = (
            isinstance(evaluation_id, int)
            and not isinstance(evaluation_id, bool)
            and evaluation_id > 0
        )

        if not is_evaluation_id_valid:
            raise ValueError("evaluation_id must be a positive integer")

    init_db()
    conn = get_connection()

    stats: dict[str, int] = {
        "selected": 0,
        "completed": 0,
        "skipped": 0,
        "failed": 0,
    }
    engine: QAEngine | None = None

    try:
        review_filter: str = ""

        if not include_reviewed:
            review_filter = """
                AND review_status IN ('pending', 'needs_review')
                AND COALESCE(reviewed, 0) = 0
                AND COALESCE(decision_source, 'automatic') <> 'manual'
            """

        evaluation_filter: str = ""
        parameters: tuple = ()

        if evaluation_id is not None:
            evaluation_filter = "AND evaluation_id=?"
            parameters = (evaluation_id,)

        rows = conn.execute(
            f"""
            SELECT *
            FROM CallEvaluations
            WHERE transcription_text IS NOT NULL
              AND TRIM(transcription_text) <> ''
              {review_filter}
              {evaluation_filter}
            ORDER BY evaluation_id
            """,
            parameters,
        ).fetchall()

        conn.commit()
        stats["selected"] = len(rows)

        for saved_row in rows:
            row: dict[str, Any] = dict(saved_row)
            current_id: int = row["evaluation_id"]

            try:
                group_id: str = str(
                    row.get("call_group_id") or ""
                ).strip()

                skip_reason: str | None = None
                transcript: str = ""
                metadata: dict[str, Any] = {}
                route: dict[str, Any] = {}
                group_snapshot: dict[str, Any] | None = None

                if not group_id:
                    skip_reason = (
                        "no recording group available to recover "
                        "timestamp evidence."
                    )
                else:
                    group_row = conn.execute(
                        """SELECT expected_segment_count,
                                  group_status,
                                  grading_token,
                                  updated_at
                           FROM CallGroups
                           WHERE call_group_id=?""",
                        (group_id,),
                    ).fetchone()
                    conn.commit()

                    if group_row is None:
                        skip_reason = "recording group no longer exists."
                    else:
                        group_snapshot = dict(group_row)

                        is_group_busy: bool = (
                            group_snapshot["group_status"]
                            in {"accumulating", "grading"}
                            or group_snapshot["grading_token"] is not None
                        )

                        if is_group_busy:
                            skip_reason = (
                                "recording group is still being processed."
                            )

                if skip_reason is None:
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
                        value: Any = row.get(key)

                        if value is not None and value != "":
                            metadata[key] = value

                    transcript, recordings, group_metadata = (
                        combined_group_transcript(conn, group_id)
                    )
                    metadata.update(group_metadata)
                    conn.commit()

                    expected_count: int | None = (
                        group_snapshot["expected_segment_count"]
                    )

                    if expected_count is not None:
                        is_count_valid: bool = expected_count > 0
                        is_count_sufficient: bool = (
                            len(recordings) >= expected_count
                        )

                        if not is_count_valid:
                            skip_reason = (
                                "invalid expected recording count."
                            )
                        elif not is_count_sufficient:
                            skip_reason = (
                                f"missing recordings: expected "
                                f"{expected_count}, found {len(recordings)}."
                            )

                    is_transcript_incomplete: bool = (
                        not recordings
                        or not transcript.strip()
                        or metadata.get("transcript_status") != "completed"
                    )

                    if (
                        skip_reason is None
                        and is_transcript_incomplete
                    ):
                        skip_reason = (
                            "group transcript is missing or incomplete."
                        )

                if skip_reason is None:
                    raw_duration: Any = metadata.get(
                        "combined_timeline_seconds"
                    )

                    if raw_duration is None:
                        raw_duration = metadata.get(
                            "audio_duration_seconds"
                        )

                    duration: float | None = None
                    is_duration_valid: bool = False

                    if (
                        raw_duration is not None
                        and not isinstance(raw_duration, bool)
                    ):
                        try:
                            duration = float(raw_duration)
                            is_duration_valid = (
                                math.isfinite(duration)
                                and duration > 0
                            )
                        except (TypeError, ValueError, OverflowError):
                            is_duration_valid = False

                    if not is_duration_valid:
                        skip_reason = (
                            "recording timeline duration is invalid."
                        )

                    if skip_reason is None:
                        raw_segments: Any = metadata.get(
                            "timestamp_segments"
                        )

                        if not isinstance(raw_segments, list):
                            skip_reason = (
                                "timestamp segments must be a list."
                            )
                        else:
                            segments: list[dict] = normalize_segments(
                                raw_segments,
                                duration,
                            )

                            metadata["timestamp_segments"] = segments

                            is_evidence_missing: bool = (
                                not segments
                                or len(segments) != len(raw_segments)
                                or bool(
                                    metadata.get(
                                        "transcript_segment_text_missing"
                                    )
                                )
                            )

                            if is_evidence_missing:
                                skip_reason = (
                                    "usable timestamp evidence is missing."
                                )

                if skip_reason is None:
                    route = select_calibration(metadata, transcript)
                    metadata.update(route)

                    if not route.get("selected_calibration"):
                        skip_reason = str(
                            route.get("calibration_selection_reason")
                            or "calibration could not be resolved."
                        )

                if skip_reason is None:
                    if engine is None:
                        engine = QAEngine()

                    analysis: dict[str, Any] = evaluate_routed_call(
                        engine,
                        transcript,
                        metadata,
                    )

                    for key, value in route.items():
                        analysis.setdefault(
                            key,
                            metadata.get(key, value),
                        )

                    row_lock: str = ""

                    if conn.backend == "postgres":
                        row_lock = " FOR UPDATE"
                    elif not conn.raw.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")

                    current_group = conn.execute(
                        """SELECT group_status, grading_token, updated_at
                           FROM CallGroups
                           WHERE call_group_id=?"""
                        + row_lock,
                        (group_id,),
                    ).fetchone()

                    is_group_unchanged: bool = (
                        current_group is not None
                        and group_snapshot is not None
                        and current_group["updated_at"]
                        == group_snapshot["updated_at"]
                        and current_group["group_status"]
                        == group_snapshot["group_status"]
                        and current_group["grading_token"] is None
                    )

                    if not is_group_unchanged:
                        skip_reason = (
                            "recording group changed during regrading; "
                            "evaluation was not saved."
                        )

                    if skip_reason is None:
                        current_evaluation = conn.execute(
                            """SELECT review_status, reviewed, decision_source
                               FROM CallEvaluations
                               WHERE evaluation_id=?"""
                            + row_lock,
                            (current_id,),
                        ).fetchone()

                        current_evaluation = conn.execute(
                            """SELECT review_status, reviewed,
                                      decision_source, grading_json
                               FROM CallEvaluations
                               WHERE evaluation_id=?"""
                            + row_lock,
                            (current_id,),
                        ).fetchone()

                        if current_evaluation is None:
                            skip_reason = "evaluation no longer exists."
                        elif not include_reviewed:
                            is_review_eligible: bool = (
                                current_evaluation["review_status"]
                                in {"pending", "needs_review"}
                                and not current_evaluation["reviewed"]
                                and current_evaluation["decision_source"]
                                != "manual"
                            )

                            if not is_review_eligible:
                                skip_reason = (
                                    "evaluation was reviewed during regrading; "
                                    "evaluation was not saved."
                                )

                                if skip_reason is None:
                                    is_result_unchanged: bool = (
                                            current_evaluation["grading_json"]
                                            == row.get("grading_json")
                                    )

                                    if not is_result_unchanged:
                                        skip_reason = (
                                            "another process updated the grading result; "
                                            "evaluation was not saved."
                                        )

                    if skip_reason is None:
                        save_evaluation(
                            conn,
                            row["call_uuid"],
                            metadata,
                            transcript,
                            analysis,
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

                if skip_reason is not None:
                    conn.rollback()
                    stats["skipped"] += 1
                    print(
                        f"Skipped {current_id}: {skip_reason}",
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
