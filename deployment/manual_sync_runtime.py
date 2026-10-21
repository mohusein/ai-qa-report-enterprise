"""Construct release binds with explicit, limited manual-intake write access.

The local read-only preview must not opt into this deployment policy.
"""
from pathlib import PurePosixPath


def release_bind_args(mounts, release_source, *, ingest_dir='/app/ingested_audio', enable_manual_sync=False):
    # Do not turn arbitrary source/credential paths into writable mounts through
    # an environment typo. This is the approved runtime's media-only mount.
    if enable_manual_sync and str(PurePosixPath(ingest_dir)) != '/app/ingested_audio':
        raise ValueError('Manual sync requires the dedicated /app/ingested_audio bind')
    result = []
    found = False
    for mount in mounts:
        if mount['Type'] != 'bind':
            raise ValueError('Expected explicit release bind mounts')
        destination = mount['Destination']
        writable = mount['RW']
        source = mount['Source']
        if destination == '/run/qa-release':
            source, writable = str(release_source), False
        if destination.endswith('/.ssh') and writable:
            raise ValueError('Credential mounts must remain read-only')
        if destination == ingest_dir:
            found = True
            if enable_manual_sync:
                writable = True
        result.extend(['-v', source + ':' + destination + (':rw' if writable else ':ro')])
    if enable_manual_sync and not found:
        raise ValueError('Dedicated intake bind is missing; do not write into the container root')
    return result
