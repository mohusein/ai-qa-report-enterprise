import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from api import transfer_workspace as workspace


@pytest.fixture(autouse=True)
def summary_state(monkeypatch):
    monkeypatch.setenv('TRANSFER_QA_REPORT_URL','http://transfer-report.internal/api/v1/transfer-qa')
    monkeypatch.setattr(workspace,'_summary_cached',None)
    monkeypatch.setattr(workspace,'_summary_at',0)


def response(summary):
    source=MagicMock()
    source.__enter__.return_value.read.return_value=json.dumps({'summary':summary,'decisions':[{'private':'not returned'}]}).encode()
    source.__enter__.return_value.headers={}
    return source


def test_summary_is_compact_and_cached():
    counts={'pass_count':502,'fail_count':28,'total_candidates':3237,'confirmed_xfer':3138}
    with patch('urllib.request.urlopen',return_value=response(counts)) as fetch:
        assert workspace.load_transfer_summary()==counts
        assert workspace.load_transfer_summary()==counts
        assert fetch.call_count==1


def test_source_failure_is_visible_without_fake_counts():
    with patch('urllib.request.urlopen',side_effect=TimeoutError):
        with pytest.raises(HTTPException) as error:workspace.load_transfer_summary()
        assert error.value.status_code==502
        assert workspace._summary_cached is None


def test_invalid_counts_are_rejected():
    with patch('urllib.request.urlopen',return_value=response({'pass_count':-1,'fail_count':28,'total_candidates':3237,'confirmed_xfer':3138})):
        with pytest.raises(HTTPException):workspace.load_transfer_summary()


def test_summary_exposes_completion_and_adjudication_backlog_without_promoting_passes():
    counts = dict(pass_count=502, fail_count=28, total_candidates=3239, confirmed_xfer=3138,
                  finalized=530, blocked=2709, blocker_counts={"awaiting_adjudication":2645})
    with patch('urllib.request.urlopen', return_value=response(counts)):
        value = workspace.load_transfer_summary()
    assert value['pass_count'] == 502
    assert value['finalized'] == 530
    assert value['blocked'] == 2709
    assert value['awaiting_adjudication'] == 2645


def test_invalid_backlog_counts_are_rejected():
    counts = dict(pass_count=502, fail_count=28, total_candidates=3239, confirmed_xfer=3138,
                  finalized=530, blocked=-1)
    with patch('urllib.request.urlopen', return_value=response(counts)):
        with pytest.raises(HTTPException): workspace.load_transfer_summary()
