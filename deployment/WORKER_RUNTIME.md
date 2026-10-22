# Processing deployment network contract

The October 22 Transfer QA investigation found `qa-worker` restarting with
`failed to resolve host 'database'`. The portal API and intake scheduler were on
both `qa-report_default` and `qa-transfer-dev`; the replacement worker retained
only `qa-report_default`. Copying Docker `HostConfig` silently loses secondary
network attachments, because those live in `NetworkSettings.Networks`.

Before creating a replacement, use the approved running portal API as the
database reference. Do not clone database settings from a historical worker.
Use this helper from the candidate checkout in the Docker create payload:

```python
from deployment.worker_runtime import release_networking
config.update(release_networking(old_worker_inspect, live_api_inspect))
```

This preserves restart policy and attaches all portal networks without reusing
the old container's IP address, endpoint identity or aliases. A database target
mismatch fails closed. The helper does not change names, credentials, media,
source mounts, transcription services, stop gates or processing state.

For an existing replacement, diagnose without changing production:

```powershell
python -m deployment.worker_runtime --worker qa-worker --reference-api qa-main-APPROVED_REV
```

After explicit deployment approval, append `--apply` to attach only missing
networks. Repeating the operation is safe. It never starts a stopped container;
a restarting container may resume automatically as soon as connectivity returns,
so **applying the network change is a production processing action**.
Release scripts outside the repository must import this helper when staging
future workers; this branch alone cannot change those host-side scripts.

Record the approved revision, previous container and network attachments before
applying. Verify the worker stays running with a stable restart count, database
DNS resolves from inside it, stage heartbeats advance, and queued recordings
produce saved evaluations. Preserve the prior container as rollback; do not
delete queues, reset attempts, or resume historical regrade jobs to test this.

Transfer QA's PASS count is finalized transfer decisions, not all saved grades.
On investigation the report had 3,240 candidates, 530 finalized decisions
(502 PASS, 28 FAIL), and 2,646 awaiting adjudication. Restoring queue processing
does not establish missing speaker/identity evidence for those historical calls.
Validate new decisions against the Transfer QA report as well as database totals;
never promote REVIEW_REQUIRED to PASS to meet a count target.

During branch validation another operator replaced/repaired the live worker:
the final read-only check found both networks attached, state `running`, zero
restarts, and a successful grading cycle. No production mutation was performed
from this branch. The safeguard is still needed for subsequent replacements.

Validation: 43 targeted Python regression tests passed (pool, streaming, saved
evaluations, Transfer QA summary and deployment guards). The opt-in real Docker
test also passed, reproducing DNS failure on disconnected networks and verifying
recovery after attachment. All 28 Transfer QA UI tests, the frontend production
build and frontend-only Docker preview build passed.
