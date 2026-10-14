from __future__ import annotations

from decimal import Decimal

from db import get_connection
from token_cost_tracker import TokenRates, TokenUsage


class TokenCostStorage:
    """
    Persistent token-cost storage for the QA Call Worker.

    Supports SQLite and PostgreSQL through the
    application's existing database connection.

    Prevents duplicate charges using request_id.
    """

    # -- constructor
    def __init__(self) -> None:
        pass

    def calculate_cost(
        self,
        usage: TokenUsage,
        rates: TokenRates,
    ) -> Decimal:

        cost = (
            Decimal(usage.uncached_input_tokens)
            * rates.uncached_input
            + Decimal(usage.cached_input_tokens)
            * rates.cached_input
            + Decimal(usage.output_tokens)
            * rates.output
        )

        return cost / Decimal("1000000")

    def save_token_cost(
        self,
        usage: TokenUsage,
        rates: TokenRates,
    ) -> Decimal:

        cost = self.calculate_cost(usage, rates)

        values = (
            usage.request_id,
            usage.call_id,
            usage.provider,
            usage.model,
            usage.uncached_input_tokens,
            usage.cached_input_tokens,
            usage.output_tokens,
            str(rates.uncached_input),
            str(rates.cached_input),
            str(rates.output),
            str(cost),
            usage.recorded_at.isoformat(),
        )

        conn = get_connection()

        try:
            conn.execute(
                """
                INSERT INTO TokenCostRecords (
                    request_id,
                    call_id,
                    provider,
                    model,
                    uncached_input_tokens,
                    cached_input_tokens,
                    output_tokens,
                    uncached_input_rate,
                    cached_input_rate,
                    output_rate,
                    request_cost,
                    recorded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO NOTHING
                """,
                values,
            )

            row = conn.execute(
                """
                SELECT *
                FROM TokenCostRecords
                WHERE request_id = ?
                """,
                (usage.request_id,),
            ).fetchone()

            if row is None:
                raise RuntimeError(
                    "Token cost record was not saved"
                )

            stored = (
                dict(row)
                if hasattr(row, "keys")
                else row.as_dict()
            )

            self._validate_existing_record(
                stored,
                usage,
                rates,
                cost,
            )

            conn.commit()

            return cost

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def _validate_existing_record(
        self,
        stored: dict,
        usage: TokenUsage,
        rates: TokenRates,
        cost: Decimal,
    ) -> None:

        expected_text = {
            "request_id": usage.request_id,
            "call_id": usage.call_id,
            "provider": usage.provider,
            "model": usage.model,
        }

        expected_tokens = {
            "uncached_input_tokens":
                usage.uncached_input_tokens,
            "cached_input_tokens":
                usage.cached_input_tokens,
            "output_tokens":
                usage.output_tokens,
        }

        expected_decimals = {
            "uncached_input_rate":
                rates.uncached_input,
            "cached_input_rate":
                rates.cached_input,
            "output_rate":
                rates.output,
            "request_cost":
                cost,
        }

        for field, expected in expected_text.items():
            if str(stored[field]) != str(expected):
                raise ValueError(
                    f"Conflicting token cost record: {field}"
                )

        for field, expected in expected_tokens.items():
            if int(stored[field]) != expected:
                raise ValueError(
                    f"Conflicting token count: {field}"
                )

        for field, expected in expected_decimals.items():
            if Decimal(str(stored[field])) != expected:
                raise ValueError(
                    f"Conflicting token cost record: {field}"
                )

        # recorded_at is intentionally excluded.
        # Retrying the same request must not create
        # another charge or produce a false conflict.

    def get_call_cost(
        self,
        call_id: str,
    ) -> Decimal:

        conn = get_connection()

        try:
            rows = conn.execute(
                """
                SELECT request_cost
                FROM TokenCostRecords
                WHERE call_id = ?
                """,
                (call_id,),
            ).fetchall()

            total = Decimal("0")

            for row in rows:
                total += Decimal(
                    str(row["request_cost"])
                )

            return total

        finally:
            conn.close()


# Preserve compatibility with existing worker imports.
_storage = TokenCostStorage()


def save_token_cost(
    usage: TokenUsage,
    rates: TokenRates,
) -> Decimal:

    return _storage.save_token_cost(
        usage,
        rates,
    )