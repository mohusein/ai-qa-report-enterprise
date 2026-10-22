"""Re-evaluate stored, unreviewed transcripts with the current rubric."""
from __future__ import annotations

import argparse
import json
import math
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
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
    import math
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from config import INGESTION_WORKER_STALE_MINUTES
    from evidence_timestamps import normalize_segments

    if evaluation_id is not None:
        is_evaluation_id_valid: bool = (
            isinstance(evaluation_id, int)
            and not isinstance(evaluation_id, bool)
            and evaluation_id > 0
        )

        if not is_evaluation_id_valid:
            raise ValueError("evaluation_id must be a positive integer")

    stale_minutes: int = INGESTION_WORKER_STALE_MINUTES

    if stale_minutes <= 0:
        raise ValueError(
            "INGESTION_WORKER_STALE_MINUTES must be positive"
        )

    init_db()

    stats: dict[str, int] = {
        "selected": 0,
        "completed": 0,
        "skipped": 0,
        "failed": 0,
    }

    # This connection only selects work.
    selection_conn = get_connection()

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

        saved_rows = selection_conn.execute(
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

        rows: list[dict[str, Any]] = [
            dict(saved_row) for saved_row in saved_rows
        ]
        selection_conn.commit()

    except Exception:
        selection_conn.rollback()
        raise

    finally:
        selection_conn.close()

    stats["selected"] = len(rows)

    class RegradeSkipped(Exception):
        """A report cannot safely be regraded right now."""

    def process_one_regrade(row: dict[str, Any]) -> str:
        """Return completed, skipped, or failed for one report."""
        current_id: int = row["evaluation_id"]
        group_id: str = str(row.get("call_group_id") or "").strip()

        worker_conn: Any = None
        claim_token: str | None = None
        heartbeat: RegradeHeartbeat | None = None

        try:
            if not group_id:
                raise RegradeSkipped(
                    "No recording group is available."
                )

            worker_conn = get_connection()

            claim_token = claim_regrade(
                worker_conn,
                group_id,
                stale_minutes,
            )

            if claim_token is None:
                raise RegradeSkipped(
                    "Another worker owns this regrade."
                )

            heartbeat = RegradeHeartbeat(
                group_id,
                claim_token,
                min(30.0, stale_minutes * 60.0 / 3.0),
            )
            heartbeat.start()

            group_row = worker_conn.execute(
                """SELECT expected_segment_count,
                          group_status,
                          grading_token,
                          updated_at
                   FROM CallGroups
                   WHERE call_group_id=?""",
                (group_id,),
            ).fetchone()
            worker_conn.commit()

            if group_row is None:
                raise RegradeSkipped(
                    "Recording group no longer exists."
                )

            group_snapshot: dict[str, Any] = dict(group_row)

            is_group_busy: bool = (
                group_snapshot["group_status"]
                in {"accumulating", "grading"}
                or group_snapshot["grading_token"] is not None
            )

            if is_group_busy:
                raise RegradeSkipped(
                    "Recording group is still being processed."
                )

            metadata: dict[str, Any] = {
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
                combined_group_transcript(worker_conn, group_id)
            )
            metadata.update(group_metadata)
            worker_conn.commit()

            expected_count: int | None = (
                group_snapshot["expected_segment_count"]
            )

            if expected_count is not None:
                is_count_valid: bool = expected_count > 0
                is_count_sufficient: bool = (
                    len(recordings) >= expected_count
                )

                if not is_count_valid:
                    raise RegradeSkipped(
                        "Expected recording count is invalid."
                    )

                if not is_count_sufficient:
                    raise RegradeSkipped(
                        f"Expected {expected_count} recordings; "
                        f"found {len(recordings)}."
                    )

            is_transcript_complete: bool = (
                bool(recordings)
                and bool(transcript.strip())
                and metadata.get("transcript_status") == "completed"
            )

            if not is_transcript_complete:
                raise RegradeSkipped(
                    "Group transcript is missing or incomplete."
                )

            raw_duration: Any = metadata.get(
                "combined_timeline_seconds"
            )

            if raw_duration is None:
                raw_duration = metadata.get("audio_duration_seconds")

            duration: float | None = None

            if not isinstance(raw_duration, bool):
                try:
                    duration = float(raw_duration)
                except (TypeError, ValueError, OverflowError):
                    duration = None

            is_duration_valid: bool = (
                duration is not None
                and math.isfinite(duration)
                and duration > 0
            )

            if not is_duration_valid:
                raise RegradeSkipped(
                    "Recording timeline duration is invalid."
                )

            raw_segments: Any = metadata.get("timestamp_segments")

            if not isinstance(raw_segments, list):
                raise RegradeSkipped(
                    "Timestamp segments must be a list."
                )

            segments: list[dict] = normalize_segments(
                raw_segments,
                duration,
            )

            is_evidence_usable: bool = (
                bool(segments)
                and len(segments) == len(raw_segments)
                and not metadata.get("transcript_segment_text_missing")
            )

            if not is_evidence_usable:
                raise RegradeSkipped(
                    "Usable timestamp evidence is missing."
                )

            # Normalization is a validation view: it intentionally drops trusted
            # review flags and other provenance. Grade the unchanged source turns.
            metadata["timestamp_segments"] = raw_segments

            # Each task owns its engine.
            engine: QAEngine = QAEngine()
            analysis: dict[str, Any] = evaluate_routed_call(
                engine,
                transcript,
                metadata,
            )

            is_calibration_resolved: bool = bool(
                metadata.get("selected_calibration")
            )

            if not is_calibration_resolved:
                raise RegradeSkipped(
                    str(
                        metadata.get("calibration_selection_reason")
                        or "Calibration could not be resolved."
                    )
                )

            # Stop before locking rows; the heartbeat uses another connection.
            heartbeat.stop()

            if heartbeat.is_ownership_lost.is_set():
                raise RegradeSkipped(
                    "Regrade ownership could not be maintained."
                )

            row_lock: str = ""

            if worker_conn.backend == "postgres":
                row_lock = " FOR UPDATE"
            elif not worker_conn.raw.in_transaction:
                worker_conn.execute("BEGIN IMMEDIATE")

            current_group = worker_conn.execute(
                """SELECT group_status, grading_token, updated_at
                   FROM CallGroups
                   WHERE call_group_id=?"""
                + row_lock,
                (group_id,),
            ).fetchone()

            is_group_unchanged: bool = (
                current_group is not None
                and current_group["updated_at"]
                == group_snapshot["updated_at"]
                and current_group["group_status"]
                == group_snapshot["group_status"]
                and current_group["grading_token"] is None
            )

            if not is_group_unchanged:
                raise RegradeSkipped(
                    "Recording group changed during regrading."
                )

            owned_claim = worker_conn.execute(
                """SELECT claim_token
                   FROM RegradeClaims
                   WHERE call_group_id=? AND claim_token=?"""
                + row_lock,
                (group_id, claim_token),
            ).fetchone()

            if owned_claim is None:
                raise RegradeSkipped(
                    "Regrade ownership expired."
                )

            current_evaluation = worker_conn.execute(
                """SELECT review_status, reviewed,
                          decision_source, grading_json
                   FROM CallEvaluations
                   WHERE evaluation_id=?"""
                + row_lock,
                (current_id,),
            ).fetchone()

            if current_evaluation is None:
                raise RegradeSkipped(
                    "Evaluation no longer exists."
                )

            is_result_unchanged: bool = (
                current_evaluation["grading_json"]
                == row.get("grading_json")
            )

            if not is_result_unchanged:
                raise RegradeSkipped(
                    "Another process updated the grading result."
                )

            is_review_eligible: bool = (
                include_reviewed
                or (
                    current_evaluation["review_status"]
                    in {"pending", "needs_review"}
                    and not current_evaluation["reviewed"]
                    and current_evaluation["decision_source"] != "manual"
                )
            )

            if not is_review_eligible:
                raise RegradeSkipped(
                    "Evaluation was reviewed during regrading."
                )

            save_evaluation(
                worker_conn,
                row["call_uuid"],
                metadata,
                transcript,
                analysis,
            )
            worker_conn.commit()

            print(
                f"Regraded {current_id}: "
                f"program={analysis.get('program')}, "
                f"score={analysis.get('score')}, "
                f"status={analysis.get('overall_status')}",
                flush=True,
            )
            return "completed"

        except RegradeSkipped as exc:
            print(
                f"Skipped {current_id}: {exc}",
                flush=True,
            )
            return "skipped"

        except Exception as exc:
            print(
                f"Failed {current_id}: "
                f"{type(exc).__name__}: {str(exc)[:500]}",
                flush=True,
            )
            return "failed"

        finally:
            if heartbeat is not None:
                heartbeat.stop()

            if worker_conn is not None:
                try:
                    worker_conn.rollback()

                    if claim_token is not None:
                        release_regrade(
                            worker_conn,
                            group_id,
                            claim_token,
                        )
                except Exception:
                    traceback.print_exc()
                finally:
                    worker_conn.close()

    # Only the main thread updates stats.
    with ThreadPoolExecutor(
        max_workers=10,
        thread_name_prefix="qa-regrade",
    ) as executor:
        futures = [
            executor.submit(process_one_regrade, row)
            for row in rows
        ]

        for future in as_completed(futures):
            try:
                outcome: str = future.result()
                stats[outcome] += 1
            except Exception:
                traceback.print_exc()
                stats["failed"] += 1

    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Include approved/reviewed calls")
    parser.add_argument("--evaluation-id", type=int, help="Regrade only one saved evaluation")
    args = parser.parse_args()
    print(json.dumps(regrade_reports(
        include_reviewed=args.all, evaluation_id=args.evaluation_id,
    ), indent=2))
