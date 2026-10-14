from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from token_cost_tracker import TokenRates, TokenUsage
from token_cost_storage import save_token_cost


def _get_value(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def record_grading_cost(
    response,
    call_id: str,
    provider: str,
    rates: TokenRates,
    model: str | None = None,
) -> Decimal:
    """
    Record actual token usage from an AI grading response.

    Supports OpenAI-compatible and Anthropic usage formats.
    """

    usage = _get_value(response, "usage")

    if usage is None:
        raise ValueError(
            "Provider response does not contain token usage"
        )

    provider_name = provider.lower()

    if provider_name != "openai":
        raise ValueError(
            f"Unsupported grading provider: {provider_name}"
        )

    input_tokens = int(
        _get_value(usage, "prompt_tokens", 0)
    )

    details = _get_value(
        usage,
        "prompt_tokens_details",
        {},
    )

    cached_tokens = int(
        _get_value(details, "cached_tokens", 0)
    )

    output_tokens = int(
        _get_value(usage, "completion_tokens", 0)
    )

    uncached_tokens = input_tokens - cached_tokens

    if uncached_tokens < 0:
        raise ValueError(
            "Cached tokens exceed total input tokens"
        )


    else:
        input_tokens = int(
            _get_value(
                usage,
                "prompt_tokens",
                _get_value(usage, "input_tokens", 0),
            )
        )

        details = _get_value(
            usage,
            "prompt_tokens_details",
            _get_value(usage, "input_tokens_details", {}),
        )

        cached_tokens = int(
            _get_value(details, "cached_tokens", 0)
        )

        output_tokens = int(
            _get_value(
                usage,
                "completion_tokens",
                _get_value(usage, "output_tokens", 0),
            )
        )

        uncached_tokens = input_tokens - cached_tokens

        if uncached_tokens < 0:
            raise ValueError(
                "Cached tokens exceed total input tokens"
            )

    request_id = _get_value(response, "id")

    if not request_id:
        raise ValueError(
            "Provider response has no stable request ID"
        )

    model_name = model or _get_value(response, "model")

    if not model_name:
        raise ValueError(
            "Model name is required for cost recording"
        )

    token_usage = TokenUsage(
        request_id=f"{provider_name}:{request_id}",
        call_id=str(call_id),
        provider=provider_name,
        model=str(model_name),
        uncached_input_tokens=uncached_tokens,
        cached_input_tokens=cached_tokens,
        output_tokens=output_tokens,
        recorded_at=datetime.now(timezone.utc),
    )

    return save_token_cost(token_usage, rates)