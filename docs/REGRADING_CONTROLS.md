# Timestamp Regrading controls

The Settings page now checks `/api/v1/admin/regrade/capabilities` before enabling
actions. Normal API deployments advertise the existing regrading write routes.
Read-only wrappers must override the capability to `writes_enabled: false` with
a reason, matching their write guard.

The production dashboard at `192.168.10.185` keeps its main runtime read-only.
Regrade routes now go to the dedicated `qa-regrade-controls-v2` service on loopback
port 8511. It uses the existing QA reviewer sign-in and same-origin POST requests.
The Settings page includes sign-in and shows when the runner is ready.

**Start full regrade** posts `sample: false`, queues all eligible XFER evaluations
once, and immediately processes them with a dedicated single-call runner. Sample
jobs use the same pipeline with representative selection. Grades retain audit
history. Only jobs explicitly started/resumed through this service are processed;
the existing ingestion workers remain paused.

Runner ownership persists in `state/jobs.json` under the service release folder.
Suspension persists in `state/jobs.suspended.json`. This release preserves the
previous runner's suspended job; it resumes only on an explicit Resume request.
The container restarts automatically and recovers its interrupted items. It does
not run application startup migrations or consume unrelated historical jobs.

The page reports request errors, prevents duplicate submissions, refreshes the
created job rather than an unrelated latest job, and gates controls by state:

- Start sample / full: no running or paused job.
- Pause: running job.
- Resume: paused job.
- Retry failed: failed items exist and the job is not running.
- Stop: cancels queued work in a running or paused job; saved grades remain.
  A call already processing may finish. Stopped jobs cannot resume or retry.
- Refresh status: available even when writes are disabled.

The page shows a live **Available to regrade** field, an **All available / Choose
a number** selector, and a **Number to regrade** field. The requested quantity must
be an integer from 1 through the current available count. Calls reserved by
running/paused jobs are excluded. Both UI and API enforce these bounds, and the
server rechecks availability when creating the job. The API field is
`max_recordings`; omitting it selects all eligible calls (or the representative
sample for sample mode).

Production service, launch script, tests, and rollback files:
`/home/itadmin/qa-report-git/deploy/regrade-limits-20261019T234758Z`.
The active static root remains `/var/www/qa-transfer-ui-20261019T204358Z`.
The release saves the prior nginx configuration and frontend index.

Validation: `npm --prefix frontend run build`, 19 isolated UI handler checks via
`node --test tests/regrade_ui.test.cjs`, and 14 service tests in the production
image with temporary SQLite data, network disabled, and model calls mocked.
Those tests cover full-job creation, processing, audit history, job ownership,
deduplication, pause/resume/retry/stop, quantity bounds, stale availability,
suspension preservation, error states, and authorization. Live routing was
also checked with authenticated non-mutating requests. Deployment did not start
a production regrade; the runner waits for the user to press a start button.
