import json
import sqlite3

import pytest
from api import development_api as development


@pytest.fixture
def blue_only(monkeypatch):
    monkeypatch.setattr(development.config, 'DIALER_SERVERS', {
        'Red Vici': {'name': ''}, 'Blue Vici': {'name': ''}, 'Green Vici': {'name': ''},
    })
    monkeypatch.setenv('DEV_TRANSCRIPT_TOKENS_PER_MINUTE', '200')


def test_only_blue_can_be_selected_or_previewed(blue_only):
    assert list(development._development_dialers()) == ['Blue Vici']
    router = development.create_development_router(lambda: 'admin')
    preview = next(route.endpoint for route in router.routes if route.path.endswith('/preview'))
    for dialer in ['Red Vici', 'Green Vici']:
        with pytest.raises(development.HTTPException) as exc:
            preview(dialer=dialer, viewer='admin')
        assert exc.value.status_code == 400


def test_estimate_includes_both_blue_sources_and_excludes_other_dialers(blue_only, monkeypatch):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE IngestedRecordings (source TEXT, metadata_json TEXT, transcription_text TEXT)')
    conn.executemany('INSERT INTO IngestedRecordings VALUES (?,?,?)', [
        ('vicidial_blue', json.dumps({'duration_seconds': 600}), None),
        ('Blue Vici', '{}', 'a' * 400),
        ('vicidial_blue', 'invalid JSON', None),
        ('vicidial_blue', json.dumps({'duration_seconds': True}), None),
        ('vicidial_red', json.dumps({'duration_seconds': 6000}), None),
        ('vicidial_green', '{}', 'a' * 4000),
    ])
    monkeypatch.setattr(development, 'get_connection', lambda: conn)
    result = development._transcription_estimate()
    assert result['recordings'] == 4
    assert result['estimated_tokens'] == 2100
    assert result['estimated_recordings'] == 2
    assert result['missing_estimates'] == 2
    assert result['pending_recordings'] == 3
    assert result['pending_estimated_tokens'] == 2000
    assert result['pending_missing_estimates'] == 2


@pytest.mark.parametrize('value', ['0', '-1', 'nan', 'inf', 'invalid'])
def test_invalid_estimate_rate_fails_explicitly(monkeypatch, value):
    monkeypatch.setenv('DEV_TRANSCRIPT_TOKENS_PER_MINUTE', value)
    with pytest.raises(development.HTTPException) as exc:
        development._transcript_token_rate()
    assert exc.value.status_code == 503


def test_category_boundaries_have_no_overlap():
    assert development._tokens('short', 600, 1000) is not None
    assert development._tokens('medium', 600, 1000) is None
    assert development._tokens('medium', 900, 1000) is not None
    assert development._tokens('medium', 1800, 1000) is None
    assert development._tokens('long', 1800, 1000) is not None
    assert development._tokens('long', 3600, 1000) is not None
    assert development._tokens('long', 3601, 1000) is None


def test_paid_grading_is_included_in_total(monkeypatch):
    monkeypatch.setattr(development.config, 'QA_PROVIDER', 'openai')
    monkeypatch.setattr(development.config, 'QA_MODEL', 'gpt-5.4-mini')
    monkeypatch.setattr(development.config, 'TRANSCRIPTION_PROVIDER', 'whisper_api')
    for name in ['QA_UNCACHED_INPUT_RATE_PER_MILLION', 'QA_OUTPUT_RATE_PER_MILLION',
                 'DEV_GRADING_PROMPT_TOKEN_ESTIMATE', 'DEV_GRADING_OUTPUT_TOKEN_ESTIMATE']:
        monkeypatch.delenv(name, raising=False)
    estimate = development._call_estimate(600, 2000)
    assert estimate['estimated_input_tokens'] == 4000
    assert estimate['estimated_output_tokens'] == 1000
    assert estimate['estimated_transcription_cost'] == '0'
    assert float(estimate['estimated_grading_cost']) == 0.0075
    assert float(estimate['estimated_total_cost']) == 0.0075


def test_unknown_paid_model_cost_is_not_reported_as_zero(monkeypatch):
    monkeypatch.setattr(development.config, 'QA_PROVIDER', 'openai')
    monkeypatch.setattr(development.config, 'QA_MODEL', 'unknown-model')
    monkeypatch.setattr(development.config, 'TRANSCRIPTION_PROVIDER', 'whisper_api')
    monkeypatch.delenv('QA_UNCACHED_INPUT_RATE_PER_MILLION', raising=False)
    monkeypatch.delenv('QA_OUTPUT_RATE_PER_MILLION', raising=False)
    result = development._call_estimate(600, 2000)
    assert result['estimated_grading_cost'] is None
    assert result['estimated_total_cost'] is None


def test_budget_uses_unrounded_cost_and_rounds_down():
    from decimal import Decimal
    result = development._budget_projection({'categories': [
        {'category': 'short', 'recordings': 3, 'estimated_grading_cost': '0.0225', 'estimated_total_cost': '0.2025'},
        {'category': 'medium', 'recordings': 0, 'estimated_grading_cost': '0', 'estimated_total_cost': '0'},
        {'category': 'long', 'recordings': 1, 'estimated_grading_cost': None, 'estimated_total_cost': None},
    ]}, Decimal('1'))
    assert result[0]['grading_cost_per_call'] == '0.0075'
    assert result[0]['grading_calls_affordable'] == 133
    assert result[0]['total_calls_affordable'] == 14
    assert result[1]['estimate_basis'] == 'duration_example'
    assert result[1]['example_minutes'] == 22.5
    assert result[2]['grading_cost_per_call'] is None


def test_budget_zero_balance_and_local_cost():
    from decimal import Decimal
    estimate = {'categories': [{'category': 'short', 'recordings': 1,
                               'estimated_grading_cost': '0', 'estimated_total_cost': '0.06'}]}
    result = development._budget_projection(estimate, Decimal('0'))[0]
    assert result['grading_zero_api_cost'] is True
    assert result['grading_calls_affordable'] is None
    assert result['total_calls_affordable'] == 0


@pytest.mark.parametrize('balance', ['NaN', 'Infinity', '-1', 'invalid', '1000000001'])
def test_budget_rejects_invalid_balance(balance):
    router = development.create_development_router(lambda: 'admin')
    endpoint = next(route.endpoint for route in router.routes if route.path.endswith('/budget'))
    with pytest.raises(development.HTTPException) as exc:
        endpoint(balance=balance, viewer='admin')
    assert exc.value.status_code == 400


def test_measured_grading_includes_retries_and_filters_model(monkeypatch):
    from decimal import Decimal
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE TokenCostRecords (call_id TEXT, provider TEXT, model TEXT, request_cost TEXT, uncached_input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER)')
    conn.executemany('INSERT INTO TokenCostRecords VALUES (?,?,?,?,?,?,?)', [
        ('call1', 'openai', 'test-model', '0.01', 100, 10, 20),
        ('call1', 'openai', 'test-model', '0.02', 200, 20, 30),
        ('call2', 'openai', 'test-model', '0.03', 300, 30, 40),
        ('call3', 'openai', 'other', '5', 1000, 0, 100),
    ])
    monkeypatch.setattr(development, 'get_connection', lambda: conn)
    monkeypatch.setattr(development.config, 'QA_PROVIDER', 'openai')
    monkeypatch.setattr(development.config, 'QA_MODEL', 'test-model')
    result = development._measured_grading(Decimal('1'))
    assert result['calls'] == 2
    assert result['requests'] == 3
    assert result['cost'] == '0.06'
    assert result['cost_per_call'] == '0.03'
    assert result['calls_affordable'] == 33
    assert result['uncached_input_tokens'] == 600
    assert result['cached_input_tokens'] == 60


def test_affordability_does_not_divide_by_rounded_recurring_average():
    from decimal import Decimal
    estimate = {'categories': [{'category': 'short', 'recordings': 3,
                               'estimated_grading_cost': '0.02', 'estimated_total_cost': '0.02'}]}
    result = development._budget_projection(estimate, Decimal('0.02'))[0]
    assert result['grading_calls_affordable'] == 3


def test_no_measured_usage_is_unknown(monkeypatch):
    from decimal import Decimal
    class Connection:
        def execute(self, *args): return self
        def fetchall(self): return []
        def close(self): pass
    monkeypatch.setattr(development, 'get_connection', Connection)
    result = development._measured_grading(Decimal('100'))
    assert result['cost'] is None
    assert result['cost_per_call'] is None
    assert result['calls_affordable'] is None
    assert result['zero_api_cost'] is False



def test_empty_long_category_uses_current_pipeline_rates(monkeypatch):
    from decimal import Decimal
    monkeypatch.setattr(development.config, 'QA_PROVIDER', 'openai')
    monkeypatch.setattr(development.config, 'QA_MODEL', 'gpt-5.4-mini')
    monkeypatch.setattr(development.config, 'TRANSCRIPTION_PROVIDER', 'openai')
    monkeypatch.setattr(development.config, 'TRANSCRIPTION_MODEL', 'gpt-4o-transcribe')
    for name, value in {'QA_UNCACHED_INPUT_RATE_PER_MILLION': '0.75',
                        'QA_OUTPUT_RATE_PER_MILLION': '4.5',
                        'DEV_GRADING_PROMPT_TOKEN_ESTIMATE': '2000',
                        'DEV_GRADING_OUTPUT_TOKEN_ESTIMATE': '1000',
                        'DEV_TRANSCRIPT_TOKENS_PER_MINUTE': '200',
                        'DEV_TRANSCRIPTION_RATE_PER_MINUTE': '0.006'}.items():
        monkeypatch.setenv(name, value)
    result = development._budget_projection({'categories': [
        {'category': 'long', 'recordings': 0, 'estimated_grading_cost': '0', 'estimated_total_cost': '0'}
    ]}, Decimal('10'))[0]
    assert result['sample_calls'] == 0
    assert result['example_minutes'] == 45
    assert result['estimate_basis'] == 'duration_example'
    assert Decimal(result['transcription_cost_per_call']) == Decimal('0.27')
    assert Decimal(result['grading_cost_per_call']) == Decimal('0.01275')
    assert Decimal(result['total_cost_per_call']) == Decimal('0.28275')
    assert result['total_calls_affordable'] == 35
    monkeypatch.setattr(development.config, 'TRANSCRIPTION_PROVIDER', 'whisper_api')
    local = development._budget_projection({'categories': [{'category': 'long', 'recordings': 0}]}, Decimal('10'))[0]
    assert Decimal(local['transcription_cost_per_call']) == 0
    assert local['total_cost_per_call'] == local['grading_cost_per_call']
