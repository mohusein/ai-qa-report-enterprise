# Failed Calls

Issue #25's former Processing Recovery section is named **Failed Calls**. It
lists processing and grading errors, excluding finalized QA results and manual
decisions. A QA FAIL is not a processing failure.

**Regrade call** queues only the selected call and reports queued, processing,
completed, review-required, or failed status. Repeated clicks reuse its active
attempt. Unrelated jobs do not block a targeted retry. The API dispatches that
job through the existing timestamp regrade processor; no ingestion worker is
started. The write feature remains controlled by `FAILED_CALLS_REGRADING_ENABLED`.

Recovery reuses stored transcripts and timestamps when available. Otherwise it
transcribes a temporary working copy of the stored audio, verifies timestamps,
and measures missing audio duration before grading. Recording ownership tokens
and a heartbeat protect this work from stale-worker recovery. Failures release
only the recovery attempt's own claim and retain the saved evaluation.

Whisper's `422 empty_transcription_output` response receives one normalized-audio
retry. Continued empty output is a processing error, with no fabricated score or
transcript. It does not fan out to another transcription provider.

For a known empty-transcription error, **Mark ringing only** lets a person who
listened confirm there was no conversation. The server also requires a single
recording, no stored transcript, and corroborating US ringback audio. This saves
**Not gradable** with no score, preserves the earlier evaluation in grade history,
and invokes no transcription or grading model. Ringback detection alone does
not classify a call as non-gradable. Unsupported audio remains a visible error.

Known empty ringback calls do not repeat paid transcription on each retry. Users
must explicitly confirm ringing only or investigate the recording. Missing audio,
provider failures, and ownership changes remain actionable per-call errors.

No database migration is required. Preview with `compose.ui-dev.yaml`, bound to
loopback, and use only read-only inspection or mocked jobs during validation.
Merge and production deployment require separate approval. Rolling back code
does not undo a queued job or saved grade; audit history remains available.
