"""top most super class, keeps track of cost of call per token"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import threading
from zoneinfo import ZoneInfo
from datetime import datetime




@dataclass(frozen=True)
class TokenRates:
    uncached_input: Decimal
    cached_input: Decimal
    output: Decimal

    def __post_init__(self) -> None:
        for rate in (
            self.uncached_input,
            self.cached_input,
            self.output,
        ):
            if not isinstance(rate, Decimal):
                raise TypeError("Token rates must use Decimal")

            if not rate.is_finite() or rate < 0:
                raise ValueError("Token rates must be finite and nonnegative")


@dataclass(frozen=True)
class TokenUsage:
    request_id: str
    call_id: str
    provider: str
    model: str
    uncached_input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    recorded_at: datetime

    # -- constructor
    def __post_init__(self) -> None:
        if not self.request_id.strip() or not self.call_id.strip():
            raise ValueError("Request ID and call ID are required")

        if self.recorded_at.utcoffset() is None:
            raise ValueError("recorded_at must include a timezone")


        for count in (
            self.uncached_input_tokens,
            self.cached_input_tokens,
            self.output_tokens,
        ):
            is_count_valid: bool = (
                isinstance(count, int)
                and not isinstance(count, bool)
                and count >= 0
            )

            if not is_count_valid:
                raise ValueError("Token counts must be nonnegative integers")


@dataclass(frozen=True)
class CostRecord:
    usage: TokenUsage
    rates: TokenRates
    cost: Decimal


class TokenCostTracker:
    """Track completed request usage without counting a request twice."""

    def __init__(
        self,
        reporting_timezone: str = "America/Phoenix",
    ) -> None:
        self._timezone: ZoneInfo = ZoneInfo(reporting_timezone)
        self._records: dict[str, CostRecord] = {}
        self._lock = threading.Lock()


    def _calculate_cost(
        self,
        usage: TokenUsage,
        rates: TokenRates,
    ) -> Decimal:
        return (
            Decimal(usage.uncached_input_tokens) * rates.uncached_input
            + Decimal(usage.cached_input_tokens) * rates.cached_input
            + Decimal(usage.output_tokens) * rates.output
        ) / Decimal("1000000")

    def _record_usage(
        self,
        usage: TokenUsage,
        rates: TokenRates,
    ) -> Decimal:
        record: CostRecord = CostRecord(
            usage=usage,
            rates=rates,
            cost=self._calculate_cost(usage, rates),
        )

        with self._lock:
            existing: CostRecord | None = self._records.get(
                usage.request_id
            )

            if existing is not None:
                if existing != record:
                    raise ValueError(
                        "Request ID already has different usage or rates"
                    )

                return existing.cost

            self._records[usage.request_id] = record

        return record.cost

    # -- local accessors
    def _get_call_cost(self, call_id: str) -> Decimal:
        total: Decimal = Decimal("0")

        with self._lock:
            for record in self._records.values():
                if record.usage.call_id == call_id:
                    total += record.cost

        return total

    def _get_daily_cost(self, reporting_date: date) -> Decimal:
        total: Decimal = Decimal("0")

        with self._lock:
            for record in self._records.values():
                request_date: date = (
                    record.usage.recorded_at
                    .astimezone(self._timezone)
                    .date()
                )

                if request_date == reporting_date:
                    total += record.cost

        return total

    def _get_token_rate(
        self,
        rates: TokenRates,
        token_type: str,
    ) -> Decimal:
        if token_type == "input":
            return rates.uncached_input

        if token_type == "cached_input":
            return rates.cached_input

        if token_type == "output":
            return rates.output

        raise ValueError("Unsupported token type")


    def _get_estimated_cost(
        self,
        input_tokens: int,
        output_tokens: int,
        rates: TokenRates,
    ) -> Decimal:
        for count in (input_tokens, output_tokens):
            is_count_valid: bool = (
                isinstance(count, int)
                and not isinstance(count, bool)
                and count >= 0
            )

            if not is_count_valid:
                raise ValueError("Estimated token counts must be nonnegative")

        input_rate: Decimal = self._get_token_rate(rates, "input")
        output_rate: Decimal = self._get_token_rate(rates, "output")

        return (
            Decimal(input_tokens) * input_rate
            + Decimal(output_tokens) * output_rate
        ) / Decimal("1000000")


    def _get_estimated_transcription_cost(
        self,
        duration_seconds: Decimal,
        rate_per_minute: Decimal,
    ) -> Decimal:
        if (
            not duration_seconds.is_finite()
            or duration_seconds <= 0
            or not rate_per_minute.is_finite()
            or rate_per_minute < 0
        ):
            raise ValueError("Invalid duration or transcription rate")

        return duration_seconds / Decimal("60") * rate_per_minute