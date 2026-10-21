import pytest
from deployment.manual_sync_runtime import release_bind_args


def mounts():
    return [dict(Type='bind', Source='/host/media', Destination='/app/ingested_audio', RW=False),
            dict(Type='bind', Source='/host/media', Destination='/home/jason/qa-report/ingested_audio', RW=False),
            dict(Type='bind', Source='/host/keys', Destination='/home/jason/qa-report/.ssh', RW=False),
            dict(Type='bind', Source='/host/source', Destination='/run/qa-release', RW=False),
            dict(Type='bind', Source='/host/state', Destination='/data/state', RW=True)]


def test_only_dedicated_intake_changes_to_writable():
    before=mounts()
    args=release_bind_args(before, '/new/source', enable_manual_sync=True)
    assert args[1::2] == ['/host/media:/app/ingested_audio:rw',
                         '/host/media:/home/jason/qa-report/ingested_audio:ro',
                         '/host/keys:/home/jason/qa-report/.ssh:ro',
                         '/new/source:/run/qa-release:ro', '/host/state:/data/state:rw']
    assert all(not m['RW'] for m in before[:-1]), 'Do not mutate the rollback configuration'


def test_preview_and_default_policy_do_not_enable_intake_writes():
    assert '/host/media:/app/ingested_audio:ro' in release_bind_args(mounts(), '/new/source')


@pytest.mark.parametrize('target', ['/run/qa-release', '/', '/app', '/home/jason/qa-report/.ssh'])
def test_reject_non_media_write_targets(target):
    with pytest.raises(ValueError):
        release_bind_args(mounts(), '/new/source', ingest_dir=target, enable_manual_sync=True)


def test_missing_intake_mount_fails_closed():
    with pytest.raises(ValueError, match='missing'):
        release_bind_args(mounts()[1:], '/new/source', enable_manual_sync=True)
