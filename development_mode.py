from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
import math
import threading
import traceback
from db import get_connection, utc_now
from typing import Any

from token_cost_tracker import TokenCostTracker, TokenRates


class DevelopmentMode(TokenCostTracker):
    def __init__(
            self,
            rates: TokenRates,
            estimated_output_share: Decimal,
            continuous_token_estimate: int,
            request_approval: Callable[[dict[str, Any], Decimal], bool],
            pull_call: Callable[[dict[str, Any]], Any],
            prepare_for_grading: Callable[[dict[str, Any], Any], None],
            transcription_rate_per_minute: Decimal = Decimal("0.006"),
    ) -> None:
        super().__init__()

        if (
                not transcription_rate_per_minute.is_finite()
                or transcription_rate_per_minute < 0
        ):
            raise ValueError(
                "Transcription rate must be finite and nonnegative"
            )

        if (
                not estimated_output_share.is_finite()
                or estimated_output_share < 0
                or estimated_output_share > 1
        ):
            raise ValueError("Output share must be between zero and one")

        if (
                not isinstance(continuous_token_estimate, int)
                or isinstance(continuous_token_estimate, bool)
                or continuous_token_estimate <= 0
        ):
            raise ValueError("Continuous token estimate must be positive")

        self._rates: TokenRates = rates
        self._estimated_output_share: Decimal = estimated_output_share
        self._continuous_token_estimate: int = continuous_token_estimate
        self._transcription_rate_per_minute: Decimal = (
            transcription_rate_per_minute
        )

        self._request_approval = request_approval
        self._pull_call = pull_call
        self._prepare_for_grading = prepare_for_grading
        self._stop_event: threading.Event = threading.Event()


    def _get_estimated_token_count(
        self,
        category: str,
        duration_seconds: float,
    ) -> int | None:
        if (
            not math.isfinite(duration_seconds)
            or duration_seconds <= 0
        ):
            raise ValueError("Call duration must be finite and positive")

        minutes: float = duration_seconds / 60.0
        category = category.strip().lower()

        if category == "short":
            if 5 <= minutes <= 10:
                return 10

        elif category == "medium":
            if 15 <= minutes < 30:
                return 100

        elif category == "long":
            if 30 <= minutes <= 60:
                return 1000

        elif category == "continuous":
            return self._continuous_token_estimate

        else:
            raise ValueError("Unsupported development category")

        return None


    def _approve_call(
        self,
        call: dict[str, Any],
        category: str,
    ) -> bool:
        if self._stop_event.is_set():
            return False

        ingestion_id: int = call["ingestion_id"]
        category = category.strip().lower()

        if self._has_declined(ingestion_id, category):
            return False

        raw_duration: Any = call.get("audio_duration_seconds")

        if isinstance(raw_duration, bool):
            raise ValueError("Call duration cannot be boolean")

        duration_seconds: float = float(raw_duration)

        estimated_tokens: int | None = self._get_estimated_token_count(
            category,
            duration_seconds,
        )

        if estimated_tokens is None:
            return False

        output_tokens: int = int(
            Decimal(estimated_tokens) * self._estimated_output_share
        )
        input_tokens: int = estimated_tokens - output_tokens

        estimated_cost: Decimal = self._get_estimated_cost(
            input_tokens,
            output_tokens,
            self._rates,
        )

        is_approved: bool = self._request_approval(
            call,
            estimated_cost,
        )

        if not isinstance(is_approved, bool):
            raise TypeError("Approval must return True or False")

        return is_approved and not self._stop_event.is_set()

    def _process_call(
        self,
        call: dict[str, Any],
        category: str,
    ) -> str:
        if self._stop_event.is_set():
            return "stopped"

        raw_duration: Any = call.get("audio_duration_seconds")

        if isinstance(raw_duration, bool):
            raise ValueError("Call duration cannot be boolean")

        duration_seconds: float = float(raw_duration)

        estimated_tokens: int | None = self._get_estimated_token_count(
            category,
            duration_seconds,
        )

        if estimated_tokens is None:
            return "outside_category"

        estimated_output_tokens: int = int(
            Decimal(estimated_tokens) * self._estimated_output_share
        )
        estimated_input_tokens: int = (
            estimated_tokens - estimated_output_tokens
        )

        estimated_cost: Decimal = self._get_estimated_cost(
            estimated_input_tokens,
            estimated_output_tokens,
            self._rates,
        )

        is_approved: bool = self._request_approval(
            call,
            estimated_cost,
        )

        if not isinstance(is_approved, bool):
            raise TypeError("Approval must return True or False")

        if self._stop_event.is_set():
            return "stopped"

        if is_approved:
            recording: Any = self._pull_call(call)
            self._prepare_for_grading(call, recording)
            return "ready_for_grading"

        return "declined"

    def _stop(self) -> None:
        self._stop_event.set()

    def _run_continuous(
        self,
        find_next_call: Callable[[], dict[str, Any] | None],
        mark_handled: Callable[[dict[str, Any], str], None],
        poll_seconds: float = 2.0,
    ) -> None:
        if not math.isfinite(poll_seconds) or poll_seconds <= 0:
            raise ValueError("poll_seconds must be finite and positive")

        while not self._stop_event.is_set():
            try:
                call: dict[str, Any] | None = find_next_call()

                if call is not None and not self._stop_event.is_set():
                    outcome: str = self._process_call(
                        call,
                        "continuous",
                    )

                    if outcome != "stopped":
                        mark_handled(call, outcome)

            except Exception:
                traceback.print_exc()

            self._stop_event.wait(poll_seconds)

            def _has_declined(
                    self,
                    ingestion_id: int,
                    category: str,
            ) -> bool:
                conn = get_connection()

                try:
                    row = conn.execute(
                        """SELECT decision
                           FROM DevelopmentCallDecisions
                           WHERE ingestion_id=? AND category=?""",
                        (ingestion_id, category),
                    ).fetchone()

                    is_declined: bool = (
                            row is not None
                            and row["decision"] == "declined"
                    )

                    conn.commit()
                    return is_declined

                except Exception:
                    conn.rollback()
                    raise

                finally:
                    conn.close()

            def _record_decision(
                    self,
                    ingestion_id: int,
                    category: str,
                    is_approved: bool,
                    estimated_cost: Decimal,
            ) -> None:
                decision: str = "approved" if is_approved else "declined"
                conn = get_connection()

                try:
                    conn.execute(
                        """INSERT INTO DevelopmentCallDecisions
                           (ingestion_id, category, decision,
                            estimated_cost, decided_at)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(ingestion_id, category) DO UPDATE SET
                               decision=excluded.decision,
                               estimated_cost=excluded.estimated_cost,
                               decided_at=excluded.decided_at""",
                        (
                            ingestion_id,
                            category,
                            decision,
                            str(estimated_cost),
                            utc_now(),
                        ),
                    )
                    conn.commit()

                except Exception:
                    conn.rollback()
                    raise

                finally:
                    conn.close()