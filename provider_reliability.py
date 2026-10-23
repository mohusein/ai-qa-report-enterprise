"""Provider failure classification and observed-capacity checks; no paid probes.

A successful preflight only means no locally observed block is active. It is
not a claim about the provider's balance, project quota, or future capacity.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import threading
import time

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError


class ProviderQuotaBlocked(RuntimeError):
    """Observed exhausted quota requires operator intervention, not a retry."""


class ProviderCooldown(RuntimeError):
    def __init__(self, retry_after):
        self.retry_after = max(0.0, float(retry_after))
        super().__init__('Provider rate-limit cooldown is active')


_QUOTA_CODES = {'insufficient_quota', 'billing_hard_limit_reached',
                'billing_not_active', 'usage_limit_reached', 'credits_exhausted'}
_lock = threading.Lock()
_observed = {}


def _error_codes(exc):
    body = getattr(exc, 'body', None)
    if not isinstance(body, dict):
        return set()
    error = body.get('error', body)
    if not isinstance(error, dict):
        return set()
    return {str(error.get(key) or '').lower() for key in ('code', 'type')}


def classify_provider_error(exc):
    if isinstance(exc, ProviderQuotaBlocked) or _error_codes(exc) & _QUOTA_CODES:
        return 'provider_quota_exhausted'
    if isinstance(exc, ProviderCooldown):
        return 'provider_rate_limited'
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, APITimeoutError)):
        return 'provider_timeout'
    if isinstance(exc, (ConnectionError, httpx.NetworkError, APIConnectionError)):
        return 'provider_connection_error'
    if isinstance(exc, APIStatusError):
        if exc.status_code == 429:
            return 'provider_rate_limited'
        if exc.status_code == 408:
            return 'provider_timeout'
        if exc.status_code >= 500:
            return 'provider_server_error'
        return 'provider_request_rejected'
    return 'provider_error'


def retryable_provider_error(exc):
    return classify_provider_error(exc) in {
        'provider_rate_limited', 'provider_timeout',
        'provider_connection_error', 'provider_server_error',
    }


def _retry_after(exc):
    if isinstance(exc, ProviderCooldown):
        return exc.retry_after
    headers = getattr(getattr(exc, 'response', None), 'headers', {})
    delays = []
    for name, divisor in [('retry-after-ms', 1000), ('retry-after', 1)]:
        value = headers.get(name)
        if value is None:
            continue
        try:
            delay = float(value) / divisor
        except (ValueError, TypeError):
            if name != 'retry-after':
                continue
            try:
                target = parsedate_to_datetime(value)
                if target.tzinfo is None:
                    target = target.replace(tzinfo=timezone.utc)
                delay = (target - datetime.now(timezone.utc)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                continue
        if math.isfinite(delay) and delay >= 0:
            delays.append(delay)
    return max(delays, default=0)


def provider_retry_delay(exc, attempt=1):
    """Exponential delay capped at one hour; honor longer provider instructions."""
    exponent = min(6, max(0, int(attempt) - 1))
    return max(min(3600, 60 * 2 ** exponent), _retry_after(exc))


def observe_provider_failure(provider, model, exc):
    code = classify_provider_error(exc)
    if code not in {'provider_quota_exhausted', 'provider_rate_limited'}:
        return
    key = (provider, model)
    with _lock:
        previous = _observed.get(key, {})
        # A subsequent rate-limit failure must not erase a terminal quota block.
        if previous.get('quota'):
            return
        attempts = previous.get('failures', 0) + 1
        _observed[key] = {
            'quota': code == 'provider_quota_exhausted', 'failures': attempts,
            'ready_at': time.monotonic() + provider_retry_delay(exc, attempts),
        }


def provider_preflight(provider, model):
    with _lock:
        state = _observed.get((provider, model), {})
        if state.get('quota'):
            raise ProviderQuotaBlocked('Provider quota is exhausted; restore quota before resuming')
        remaining = state.get('ready_at', 0) - time.monotonic()
        if remaining > 0:
            raise ProviderCooldown(remaining)


def observe_provider_success(provider, model):
    with _lock:
        state = _observed.get((provider, model), {})
        if not state.get('quota'):
            _observed.pop((provider, model), None)


def reset_provider_state():
    """Clear observed blocks after an explicit capacity repair (also for tests)."""
    with _lock:
        _observed.clear()
