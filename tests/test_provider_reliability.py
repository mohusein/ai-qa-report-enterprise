from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import httpx
from openai import APIStatusError, APITimeoutError
import pytest

import config
import engine
import provider_reliability as reliability
from grading_budget import Budget, BudgetExceeded, bounded_grading, budget_client, can_request, request_units


@pytest.fixture(autouse=True)
def isolated_provider_state():
    reliability.reset_provider_state()
    yield
    reliability.reset_provider_state()


def status_error(status=429, body=None, headers=None):
    response = httpx.Response(status, headers=headers, request=httpx.Request('POST', 'https://synthetic.invalid'))
    return APIStatusError('private provider message must not be persisted', response=response, body=body)


@pytest.mark.parametrize('code', ['insufficient_quota', 'billing_hard_limit_reached', 'billing_not_active'])
def test_exhausted_quota_is_terminal_even_when_provider_returns_429(code):
    from ingestion.worker import retryable_grading_error
    exc = status_error(body={'error': {'code': code}})
    assert reliability.classify_provider_error(exc) == 'provider_quota_exhausted'
    assert not retryable_grading_error(exc)


@pytest.mark.parametrize('status,retry', [(400, False), (401, False), (408, True), (429, True), (500, True), (503, True)])
def test_transient_status_classification(status, retry):
    assert reliability.retryable_provider_error(status_error(status)) is retry


def test_sdk_timeout_has_its_own_recoverable_reason():
    exc = APITimeoutError(request=httpx.Request('POST', 'https://synthetic.invalid'))
    assert reliability.classify_provider_error(exc) == 'provider_timeout'
    assert reliability.retryable_provider_error(exc)


def test_backoff_is_exponential_and_respects_provider_delay():
    exc = status_error(headers={'Retry-After': '180'})
    assert [reliability.provider_retry_delay(TimeoutError(), attempt) for attempt in (1, 2, 3, 9)] == [60, 120, 240, 3600]
    assert reliability.provider_retry_delay(exc, 1) == 180
    assert reliability.provider_retry_delay(status_error(headers={'Retry-After': '7200'})) == 7200
    assert reliability.provider_retry_delay(status_error(headers={'retry-after-ms': '150000'})) == 150
    future = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=180))
    assert 178 <= reliability.provider_retry_delay(status_error(headers={'Retry-After': future})) <= 180
    assert reliability.provider_retry_delay(status_error(headers={'Retry-After': 'NaN'})) == 60


def test_observed_rate_limit_blocks_without_paid_probe_and_recovers_after_delay(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(reliability.time, 'monotonic', lambda: now[0])
    reliability.observe_provider_failure('openai', 'model', status_error(headers={'Retry-After': '180'}))
    with pytest.raises(reliability.ProviderCooldown) as caught:
        reliability.provider_preflight('openai', 'model')
    assert caught.value.retry_after == 180
    reliability.provider_preflight('openai', 'other-model')
    now[0] += 181
    reliability.provider_preflight('openai', 'model')
    reliability.observe_provider_failure('openai', 'model', status_error())
    with pytest.raises(reliability.ProviderCooldown) as caught:
        reliability.provider_preflight('openai', 'model')
    assert caught.value.retry_after == 120
    now[0] += 121
    reliability.observe_provider_success('openai', 'model')
    reliability.provider_preflight('openai', 'model')


def test_quota_block_remains_until_explicit_repair(monkeypatch):
    now = [1.0]
    monkeypatch.setattr(reliability.time, 'monotonic', lambda: now[0])
    reliability.observe_provider_failure('openai', 'model', status_error(body={'code': 'insufficient_quota'}))
    now[0] += 86400
    reliability.observe_provider_failure('openai', 'model', status_error())
    reliability.observe_provider_success('openai', 'model')
    with pytest.raises(reliability.ProviderQuotaBlocked):
        reliability.provider_preflight('openai', 'model')
    reliability.reset_provider_state()
    reliability.provider_preflight('openai', 'model')


def fake_client(create):
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    client.settings = []
    client.with_options = lambda **kwargs: (client.settings.append(kwargs) or client)
    return client


def test_quota_rejection_consumes_one_attempt_then_prevents_new_requests(monkeypatch):
    monkeypatch.setattr(config, 'QA_PROVIDER', 'openai')
    calls = []
    def create(**options):
        calls.append(options)
        raise status_error(body={'code': 'insufficient_quota'})
    client = fake_client(create)
    first = Budget(max_requests=3)
    with bounded_grading(first), pytest.raises(APIStatusError):
        budget_client(client).chat.completions.create(model='model', messages=[])
    second = Budget(max_requests=3)
    with bounded_grading(second), pytest.raises(reliability.ProviderQuotaBlocked):
        budget_client(client).chat.completions.create(model='model', messages=[])
    assert len(calls) == 1
    assert (first.requests, first.usage_missing_requests) == (1, 1)
    assert (second.requests, second.reserved_units, second.usage_missing_requests) == (0, 0, 0)
    assert client.settings == [{'timeout': 120, 'max_retries': 0}] * 2


@pytest.mark.parametrize('usage,expected', [
    (None, (0, 0, 1)),
    ({'prompt_tokens': 123, 'completion_tokens': 45}, (123, 45, 0)),
    (SimpleNamespace(prompt_tokens=10, completion_tokens=20), (10, 20, 0)),
    ({'prompt_tokens': 5}, (5, 0, 1)),
    ({'prompt_tokens': -3, 'completion_tokens': 'invalid'}, (0, 0, 1)),
])
def test_usage_missing_is_explicit_and_never_breaks_a_valid_response(monkeypatch, usage, expected):
    monkeypatch.setattr(config, 'QA_PROVIDER', 'openai')
    response = SimpleNamespace(usage=usage)
    client = fake_client(lambda **kwargs: response)
    budget = Budget(max_requests=1)
    with bounded_grading(budget):
        assert budget_client(client).chat.completions.create(model='model', messages=[]) is response
        assert not can_request({'model': 'model'})
    assert (budget.input_tokens, budget.generated_tokens, budget.usage_missing_requests) == expected
    assert budget.requests == 1


@pytest.mark.parametrize('provider,limit_key', [('openai', 'max_completion_tokens'), ('ollama', 'max_tokens')])
def test_preflight_units_match_actual_limits_without_double_reservation(monkeypatch, provider, limit_key):
    monkeypatch.setattr(config, 'QA_PROVIDER', provider)
    options = dict(model='model', messages=[{'role': 'user', 'content': 'é'}], max_tokens=99999, max_completion_tokens=99999)
    budget = Budget(max_requests=1, output_tokens=50)
    exact_units = request_units(options, budget)
    budget.max_units = exact_units
    calls = []
    client = fake_client(lambda **kwargs: calls.append(kwargs) or SimpleNamespace(usage=None))
    with bounded_grading(budget):
        assert can_request(options)
        budget_client(client).chat.completions.create(**options)
        with pytest.raises(BudgetExceeded):
            budget_client(client).chat.completions.create(**options)
    assert calls[0][limit_key] == 50
    assert ('max_tokens' if limit_key != 'max_tokens' else 'max_completion_tokens') not in calls[0]
    assert budget.reserved_units == exact_units


@pytest.mark.parametrize('name,value', [('max_requests', True), ('max_requests', 1.5), ('output_tokens', True), ('max_units', float('nan'))])
def test_budget_limits_reject_non_integer_values(name, value):
    budget = Budget()
    setattr(budget, name, value)
    with pytest.raises(ValueError), bounded_grading(budget):
        pass


def test_completed_response_usage_recording_uses_configured_prices(monkeypatch):
    monkeypatch.setattr(engine, 'QA_PROVIDER', 'openai')
    for name, value in [('QA_UNCACHED_INPUT_RATE_PER_MILLION', '2'), ('QA_CACHED_INPUT_RATE_PER_MILLION', '1'), ('QA_OUTPUT_RATE_PER_MILLION', '3')]:
        monkeypatch.setenv(name, value)
    recorded = []
    monkeypatch.setattr(engine, 'record_grading_cost', lambda **kwargs: recorded.append(kwargs))
    response = SimpleNamespace(usage=None)
    engine.record_provider_usage(response, {'call_group_id': 'synthetic'})
    assert recorded[0]['response'] is response
    assert recorded[0]['call_id'] == 'synthetic'
    assert str(recorded[0]['rates'].output) == '3'


def test_missing_prices_does_not_invent_cost_or_block_grading(monkeypatch):
    monkeypatch.setattr(engine, 'QA_PROVIDER', 'openai')
    monkeypatch.delenv('QA_OUTPUT_RATE_PER_MILLION', raising=False)
    monkeypatch.setattr(engine, 'record_grading_cost', lambda **kwargs: pytest.fail('must not record invented prices'))
    engine.record_provider_usage(SimpleNamespace(), {'call_group_id': 'synthetic'})
