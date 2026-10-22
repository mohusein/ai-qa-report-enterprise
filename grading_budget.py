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
    return len(json.dumps(options, ensure_ascii=False).encode()) + budget.output_tokens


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
    if (not 1 <= budget.max_requests <= 3 or not 1 <= budget.output_tokens <= 8192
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
        options = dict(options)
        options.pop('max_tokens', None)
        options['max_tokens' if QA_PROVIDER == 'ollama' else 'max_completion_tokens'] = budget.output_tokens
        units = request_units(options, budget)
        if not can_request(options):
            raise BudgetExceeded('Recovery provider budget exhausted')
        budget.requests += 1
        budget.reserved_units += units
        try:
            response = transport.chat.completions.create(**options)
        except Exception:
            budget.usage_missing_requests += 1
            raise
        usage = getattr(response, 'usage', None)
        if usage is None:
            budget.usage_missing_requests += 1
        budget.input_tokens += int(getattr(usage, 'prompt_tokens', 0) or 0)
        budget.generated_tokens += int(getattr(usage, 'completion_tokens', 0) or 0)
        return response
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
