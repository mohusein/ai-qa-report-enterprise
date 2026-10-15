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
