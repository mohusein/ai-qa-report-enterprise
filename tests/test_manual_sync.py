from types import SimpleNamespace
import subprocess

import pytest

from api import manual_sync


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(manual_sync, 'INGEST_DIR', tmp_path / 'intake')
    monkeypatch.setenv('INGEST_DIR', str(tmp_path / 'intake'))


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


def test_readonly_storage_fails_before_child_or_connector_work(monkeypatch):
    import errno
    def readonly(*args, **kwargs):
        raise OSError(errno.EROFS, 'Read-only file system')
    monkeypatch.setattr(manual_sync.tempfile, 'TemporaryFile', readonly)
    monkeypatch.setattr(manual_sync.subprocess, 'run', lambda *args, **kwargs: pytest.fail('Must not start intake'))
    with pytest.raises(manual_sync.HTTPException) as exc:
        manual_sync.run_manual_sync(5)
    assert exc.value.status_code == 503
    assert 'writable intake volume' in exc.value.detail
    assert 'Refresh status only checks health' in exc.value.detail


def test_writable_storage_probe_leaves_no_files():
    manual_sync.check_sync_storage()
    assert list(manual_sync.INGEST_DIR.iterdir()) == []


def test_real_child_completes_with_isolated_fake_connector(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    hook = tmp_path / 'child_hook'
    hook.mkdir()
    (hook / 'sitecustomize.py').write_text("""
import os
from pathlib import Path
assert os.environ['DATABASE_URL'].startswith('sqlite:///')
import db
db.DB_PATH = Path(os.environ['DATABASE_URL'].removeprefix('sqlite:///'))
assert db.DB_PATH.name == 'child-test.db'
db.init_db()
import vicidial_db_sync as sync
class FakeConnector:
    def __init__(self, source, route, limit):
        self.source_name, self.route = source, route
        assert limit == 5
    def sync_once(self):
        Path(os.environ['INGEST_DIR'], 'synthetic-recording.txt').write_text('synthetic test data only')
        return {'observed': 1, 'attempted': 1, 'downloaded': 1, 'skipped': 0, 'failed': 0}
sync.ENABLE_VICIDIAL_FTP_RECORDINGS = True
sync.VICIDIAL_SOURCE_ROUTES = {'synthetic_test': {'enabled': True}}
sync.VicidialRecordingConnector = FakeConnector
""")
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///' + str(tmp_path / 'child-test.db'))
    monkeypatch.setenv('PYTHONPATH', str(hook) + os.pathsep + str(Path(__file__).resolve().parents[1]))
    real_run = manual_sync.subprocess.run
    captured = []
    def capture(*args, **kwargs):
        value = real_run(*args, **kwargs)
        captured.append(value)
        return value
    monkeypatch.setattr(manual_sync.subprocess, 'run', capture)
    result = manual_sync.run_manual_sync(5)
    assert result['summary']['downloaded'] == 1, captured[0].stderr
    assert result['summary']['connectors_failed'] == 0
    assert (manual_sync.INGEST_DIR / 'synthetic-recording.txt').read_text() == 'synthetic test data only'
    assert (manual_sync.INGEST_DIR / 'vicidial-connector-health.json').is_file()
    assert (manual_sync.INGEST_DIR / '.vicidial-sync.lock').is_file()
