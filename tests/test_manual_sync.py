from types import SimpleNamespace
import subprocess

import pytest

from api import manual_sync


def test_sync_process_isolated_from_dashboard_database_settings(monkeypatch):
    monkeypatch.setenv('PGOPTIONS', '-c default_transaction_read_only=on')
    import os

    def run(arguments, **kwargs):
        assert arguments[-2:] == ['--run', '5']
        assert kwargs['env']['PGOPTIONS'] == '-c default_transaction_read_only=off'
        assert os.environ['PGOPTIONS'] == '-c default_transaction_read_only=on'
        return SimpleNamespace(returncode=0, stdout='log\nQA_MANUAL_SYNC_RESULT={"status":"already_running"}\n')

    monkeypatch.setattr(manual_sync.subprocess, 'run', run)
    assert manual_sync.run_manual_sync(5) == {'status': 'already_running'}


def test_anonymous_request_does_not_start_a_sync(monkeypatch):
    def forbidden(*args):
        raise AssertionError('A sync must not run anonymously')

    monkeypatch.setattr(manual_sync, 'run_manual_sync', forbidden)
    router = manual_sync.create_manual_sync_router(lambda: 'anonymous')
    with pytest.raises(manual_sync.HTTPException) as exc:
        router.routes[0].endpoint(manual_sync.ManualSyncRequest(), viewer='anonymous')
    assert exc.value.status_code == 403


@pytest.mark.parametrize('returncode,stdout', [(1, 'private error details'), (0, 'no result'), (0, 'QA_MANUAL_SYNC_RESULT=invalid')])
def test_failed_child_is_not_reported_as_success(monkeypatch, returncode, stdout):
    monkeypatch.setattr(manual_sync.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=returncode, stdout=stdout))
    with pytest.raises(manual_sync.HTTPException) as exc:
        manual_sync.run_manual_sync(5)
    assert exc.value.status_code == 503
    assert 'private error details' not in exc.value.detail


def test_sync_timeout_explains_partial_completion(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('sync', 240)

    monkeypatch.setattr(manual_sync.subprocess, 'run', timeout)
    with pytest.raises(manual_sync.HTTPException) as exc:
        manual_sync.run_manual_sync(5)
    assert exc.value.status_code == 504
    assert 'already have synced' in exc.value.detail
