# Manual sync storage contract

A dashboard-only container can read recordings through a read-only bind. The authenticated Sync now action also writes the shared intake lock, connector-health JSON, and downloaded recordings into `INGEST_DIR`. Database permissions alone cannot make that filesystem writable.

For an approved deployment that enables manual sync, retain the read-only container root and source/credential mounts. Give only the dedicated `/app/ingested_audio` bind write access, using the same persistent host directory as before. Keep the alternate historical audio mount read-only. Existing recordings, playback paths, and the shared scheduler lock stay in place; do not relocate the lock into `/tmp` or bypass it.

The release runner should replace its hand-built bind loop with:

```python
from deployment.manual_sync_runtime import release_bind_args
args += release_bind_args(old['Mounts'], code,
                          ingest_dir=env['INGEST_DIR'], enable_manual_sync=True)
```

Use the helper from the candidate source checkout. This is an explicit release-runner opt-in, not an application setting that silently changes live mounts. The helper fails if the dedicated bind is missing or a source/credential directory would be selected. It does not run Docker or alter a running container itself.

Do not change `compose.ui-dev.yaml` to enable real ingestion. Local UI previews retain read-only media and no workers. Test the writer in a disposable container with a temporary intake directory and fake connectors, then check the candidate's mount policy before routing users to it. Never run a real sync against .185 until the user approves deployment and that verification.

The API now checks storage before launching the sync child and gives an actionable error if the mount is read-only, full, or inaccessible. It preserves authenticated access, the bounded five-recording default, shared lock behavior, and the child-only database-write setting. This preflight is a diagnostic guard; the approved runtime bind change is required to repair the confirmed deployment failure.
