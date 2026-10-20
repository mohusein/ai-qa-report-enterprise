# Failed Calls

Issue #25's former Processing Recovery section is exposed in the portal as
**Failed Calls**. The list contains evaluations with processing/grading errors,
not calls whose authoritative QA result is FAIL. Manual decisions and finalized
results are excluded.

Portal users can queue a single call using **Regrade call**. The server checks its
current failure state, XFER/program scope, stored transcript and timestamp
availability, and existing regrade work inside a transaction. Repeated requests
reuse an active attempt; another running/paused job prevents starting a new one.
The existing timestamp regrade worker processes the queue and preserves grade
history. Original grades/errors are retained until the worker processes a call.

The page polls the specific attempt without overlapping requests, reporting
queued, processing, completed, review-required, or failed status. A successful
queue submission is not presented as a successful grade. Refresh recovers a
failed status request. Regrading can consume grading API credits.

## Deployment

The default is read-only. Keep `FAILED_CALLS_REGRADING_ENABLED=false` in
`compose.ui-dev.yaml`; UI preview tests must never launch ingestion/regrade
workers or make paid grading calls.

For an approved production deployment, verify that the existing timestamp
regrade runner is available, writable, and uses the same database before setting
`FAILED_CALLS_REGRADING_ENABLED=true` on the API service. Keep the current
dashboard-access rules used by the existing regrade endpoints. The internal
portal does not require a separate reviewer sign-in; authenticated deployments
still enforce their dashboard access policy. No database migrations are needed.

Use the ordinary release/deployment record and rollback process. Rolling back
the UI/API does not undo an already queued job or a saved grade; existing job
controls and audit history continue to apply.
