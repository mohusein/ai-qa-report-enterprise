# Failed Calls

Issue #25's former Processing Recovery section is exposed in the portal as
**Failed Calls**. The list contains evaluations with processing/grading errors,
not calls whose authoritative QA result is FAIL. Manual decisions and finalized
results are excluded.

Portal users can queue a single call using **Regrade call**. The server checks its
current failure state, XFER/program scope, and existing work on that same call inside a transaction. Repeated requests reuse an active attempt; unrelated jobs do not block a targeted retry.
The existing timestamp regrade worker processes the queue and preserves grade
history. Original grades/errors are retained until the worker processes a call.

The page polls the specific attempt without overlapping requests, reporting
queued, processing, completed, review-required, or failed status. A successful
queue submission is not presented as a successful grade. Refresh recovers a
failed status request. Regrading can consume grading API credits.

## Execution and deployment

A button click queues one call and dispatches that exact job in an API background
task using the existing timestamp regrade processor. It starts no ingestion
workers and processes no unrelated jobs. Atomic item claims prevent duplicate
grading if another worker is present. Clicking a queued call again can resume
an attempt interrupted by an API restart.

The default flag is false. At the user's explicit request to make the local
button usable, compose.ui-dev.yaml enables FAILED_CALLS_REGRADING_ENABLED for
this one action. This is an exception to the usual read-only preview setup;
regrading only runs after a user clicks the button. Tests use mocked grading and
must not click real paid regrades or start ingestion workers.

For an approved production deployment, set FAILED_CALLS_REGRADING_ENABLED=true
on the API service. Existing dashboard-access rules apply; there is no separate
reviewer sign-in. No database migration is needed.

The editable overall score is clamped to 0–100 during input and loading. The API
also rejects out-of-range scores. Invalid stored historical scores are labelled
invalid rather than displayed as percentages or silently rewritten.

Use the ordinary release/deployment record and rollback process. Rolling back
the UI/API does not undo an already queued job or a saved grade; existing job
controls and audit history continue to apply.

Missing transcripts or timestamp segments are recovered from the stored audio before grading. Recovery uses a temporary working copy and recording ownership checks. Existing usable transcripts are reused. Missing duration is measured from actual audio. Provider failures preserve the previous grade and release the recording claim.

Per-call regrade errors appear next to the clicked button. Manual-score validation and success appear beside Save; a saved score refreshes the Failed Calls list without discarding an in-progress AI attempt.

## Change summary — October 20, 2026

- Fixed failed-call regrading to recover missing transcripts and timestamps before
  grading, with progress and errors shown for the selected call.
- Improved manual-score feedback and list refresh. Scores remain within 0–100.
- Recognized Whisper's empty-output response and added one bounded retry with
  normalized audio. Other provider errors remain visible.
- Added **Mark ringing only** for someone who listened and confirmed there is no
  conversation. Confirmation requires one recording, an existing empty-ASR
  failure, no stored transcript, and locally verified US ringback tones. It saves
  **Not gradable** with no score, preserves the previous grade in history, and
  makes no transcription or grading request.
- Prevented repeated AI requests for known empty ringback recordings. Tone
  detection alone never automatically discards a possible conversation.

Validation completed: relevant API/audio/regrade tests, 127 UI tests, frontend
production build, and frontend-only Docker preview checks passed. Read-only
checks confirmed call 1498 met the ringing-only eligibility conditions; the
verification did not resend its audio or change its grade.

At the time of this entry, these corrections were available in the local preview
on `codex/fix-failed-call-recovery-feedback` through draft PR #65. Latest main had
been integrated into the development branch. Merge and production deployment
remained pending approval; the issue remained open.
