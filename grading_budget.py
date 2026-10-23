"""Opt-in per-call provider limits for controlled recovery runs."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from types import SimpleNamespace

_current = ContextVar('qa_recovery_budget', default=None)


class BudgetExceeded(RuntimeError):
    pass


def request_units(options, budget):
    options = dict(options)
    options.pop('max_tokens', None)
    options.pop('max_completion_tokens', None)
    return len(json.dumps(options, ensure_ascii=False).encode('utf-8')) + budget.output_tokens


def can_request(options):
    budget = _current.get()
    return budget is None or (budget.requests < budget.max_requests and
        budget.reserved_units + request_units(options, budget) <= budget.max_units)


@dataclass
class Budget:
    max_requests: int = 2
    max_units: int = 200000  # Conservative input UTF-8 bytes + reserved output tokens.
    output_tokens: int = 4096
    timeout_seconds: int = 120
    requests: int = 0
    reserved_units: int = 0
    input_tokens: int = 0
    generated_tokens: int = 0
    usage_missing_requests: int = 0


@contextmanager
def bounded_grading(budget):
    limits = (budget.max_requests, budget.max_units, budget.output_tokens, budget.timeout_seconds)
    if (any(type(value) is not int for value in limits)
            or not 1 <= budget.max_requests <= 3 or not 1 <= budget.output_tokens <= 8192
            or not 1 <= budget.timeout_seconds <= 180 or not 1 <= budget.max_units <= 500000):
        raise ValueError('Recovery budget is outside permitted limits')
    token = _current.set(budget)
    try:
        yield budget
    finally:
        _current.reset(token)


def budget_client(client):
    budget = _current.get()
    if budget is None:
        return client
    # Disable hidden SDK retries so the request ceiling includes every attempt.
    transport = client.with_options(timeout=budget.timeout_seconds, max_retries=0)
    def create(**options):
        from config import QA_PROVIDER
        from provider_reliability import (provider_preflight, observe_provider_failure,
                                          observe_provider_success)
        options = dict(options)
        options.pop('max_tokens', None)
        options.pop('max_completion_tokens', None)
        options['max_tokens' if QA_PROVIDER == 'ollama' else 'max_completion_tokens'] = budget.output_tokens
        units = request_units(options, budget)
        if not can_request(options):
            raise BudgetExceeded('Recovery provider budget exhausted')
        model = options.get('model', '')
        provider_preflight(QA_PROVIDER, model)
        budget.requests += 1
        budget.reserved_units += units
        try:
            response = transport.chat.completions.create(**options)
        except Exception as exc:
            budget.usage_missing_requests += 1
            observe_provider_failure(QA_PROVIDER, model, exc)
            raise
        observe_provider_success(QA_PROVIDER, model)
        def value(obj, key):
            return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
        usage = value(response, 'usage')
        counts = [value(usage, key) for key in ('prompt_tokens', 'completion_tokens')]
        if any(type(count) is not int or count < 0 for count in counts):
            budget.usage_missing_requests += 1
        # Keep partial known usage, but never present missing/malformed fields
        # as a complete zero-cost provider response.
        budget.input_tokens += counts[0] if type(counts[0]) is int and counts[0] >= 0 else 0
        budget.generated_tokens += counts[1] if type(counts[1]) is int and counts[1] >= 0 else 0
        return response
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
