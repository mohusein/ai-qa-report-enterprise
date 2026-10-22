# Worker scaling diagnosis and release checklist

## Observed October 22, 2026 (read-only production checks)

Transfer QA's 502 is finalized PASS decisions, not a 502-call capacity limit.
The source report contains 3,239 transfer candidates, 3,138 call-bound records,
530 finalized decisions (502 PASS, 28 FAIL), and 2,709 blocked decisions.
Blocker counts overlap: 2,645 awaiting adjudication, 101 transfer identity evidence,
11 non-gradable, 4 processing recovery, and 1 persistence repair.
Unresolved speaker attribution is a frequent adjudication reason. Adding threads
cannot supply missing reviewed evidence or authorize binary decisions.

The production database contains 3,241 saved evaluations across all sources.
Blue has 2,415 discovered records without downloaded audio, 37 queued records
with local paths and no processing attempts, and 58 download failures.
The two existing worker containers were paused; the named user worker service
and system sync timer were inactive. No workers were resumed by this change.

## Implementation

PostgreSQL continuous workers use independent pools: transcription concurrency
`INGESTION_WORKER_CONCURRENCY` (default 3), grading concurrency
`INGESTION_GRADING_CONCURRENCY` (default inherits transcription concurrency),
one backup worker, and one regrade worker. Each processing thread claims one
item at a time with existing database ownership tokens, heartbeats, retry limits,
and SKIP LOCKED semantics. Thousands of calls remain in the durable database,
not thousands of threads or an unbounded in-memory executor queue.

A slow transcription or backup cannot consume grading slots. Failed cycles log
only stage, worker number, and exception type, then retry after the poll delay;
transient failures do not silently reduce the pool. Schema migrations run once
at process startup rather than once per recording in every worker. SQLite keeps
one serial loop for processing and regrading. SIGINT/SIGTERM stop new claims and
allow in-flight work to finish; configured provider timeouts still apply.

The Transfer QA summary exposes finalized, blocked, and adjudication counts,
which the page displays separately from PASS. No unresolved result is promoted.

## Tests and capacity limits

Synthetic-provider stress tests drain 5,000 items per processing stage with a
blocked transcriber and bounded concurrency, save 2,000 real database evaluations
with no duplicates or abandoned grading tokens (verified on SQLite and disposable PostgreSQL), and ingest 1,200 unique synthetic
recordings across bounded 100-download runs. Providers and downloads are mocked;
these tests establish queue correctness, not production speech-model throughput.

Real completion time depends on audio length, Whisper capacity, provider rate
limits, network/download speed, and adjudication evidence. Do not promise a
next-day final-decision total from a synthetic stress-test duration.

The platform-compatible Python regression suite and all UI tests passed. The
Windows full run hit the existing POSIX `fcntl` subprocess-sync test; that test
and the worker/load/summary suite passed in the Linux preview container using
temporary databases. The production frontend and frontend-only Docker builds
passed. The local preview has two fewer candidates than the production snapshot;
its counts are read from its isolated database and are not substituted for live counts.

## After explicit merge and deployment approval

1. Record the approved revision and current rollback images/service definitions.
2. Deploy a fresh worker image from that revision. Do not blindly unpause parked
   historical worker containers: their code and start gates may be obsolete.
3. Start exactly one intended continuous worker service with the chosen pool
   settings, and verify startup logs list the expected stage counts.
4. Restore the intended Blue-only sync scheduler after verifying its routes,
   recording access, and last successful download. Bounded runs must repeat;
   discovered records without files cannot be graded by processing workers.
5. Observe queued -> transcribing -> grading -> completed counts and provider
   failures for a representative batch before increasing concurrency. Derive
   hourly throughput from actual completions and recording minutes.
6. Handle missing speaker attribution through the reviewed-evidence/adjudication
   workflow; distinguish it from retryable provider failures. Do not relabel
   blocked, non-gradable, or identity-unresolved calls to increase PASS counts.
7. Verify the Transfer QA candidate/finalized/blocked counts and monitor progress.

This branch does not merge, deploy, enable ingestion, or run paid model requests.


## Follow-up streaming audit

- Transfer discovery previously enriched every candidate before the first
  download. It now emits recordings incrementally and stops querying upstream
  once the bounded download budget is consumed. Legacy archive discovery pages
  through the window instead of permanently repeating the oldest 500 records.
- A full successful scheduled batch resumes after one second rather than
  sleeping the normal five-minute interval while a backlog remains. Idle and
  failed batches retain the configured poll delay.
- Production EXPLAIN confirmed a sequential scan for every stable
  `(source, record_id)` duplicate lookup. Startup migration now creates
  `idx_ingestion_source_record`; an upgrade/query-plan regression verifies use.
- Dialer connection failures and close failures now always close the QA database
  connection as well, preventing a leak across repeated sync failures.
- Calibration routing now happens before optional agent-name extraction.
  Unrouted calls make no agent-name request. Authoritative dialer agent names
  avoid that redundant model call and retain explicit metadata-only provenance;
  they do not count as spoken identity or speaker-role evidence. If optional
  extraction fails, verified calibration grading can still run with a labelled
  metadata/username fallback.
- The shared engine model client is initialized once under a lock. Calls use
  `QA_REQUEST_TIMEOUT_SECONDS` (default 180) and `QA_REQUEST_MAX_RETRIES` (default 1)
  instead of unconfigured SDK waits/retries. A request may use the timeout once
  per SDK attempt; grading response validation can also request a second answer.
- Remote Whisper HTTP 408/429 are treated as transient backpressure, like 5xx,
  so the existing durable requeue path handles them. No transcription model,
  audio chunking, diarization, speaker roles, or evidence validation was changed.

Tests include a continuously fed 3,237-call synthetic pipeline (grading starts
before transcription finishes), lazy source discovery, paging past 500,
backlog scheduling, concurrent engine-client initialization, transport retry
classification, index migration, and connection-failure cleanup. Production
workers remain untouched; actual throughput still requires a controlled rollout
and measurements against the transcription service and provider rate limits.

- Transient grading provider failures (timeouts, connection errors, HTTP 408/429
  and 5xx) release the grading lease, preserve the grading-attempt budget, and
  schedule a retry via `ready_after` using `GRADING_RETRY_SECONDS` (default 60).
  Ready groups continue to flow through other slots. Expected segment counts
  cannot bypass the cooldown. No placeholder evaluation is saved for an outage;
  permanent errors retain the existing bounded failure/review path.

PostgreSQL follow-up validation also confirmed an Index Scan using
`idx_ingestion_source_record`, and verified that a stale grading token cannot
requeue a call, a successful retry releases its token, the attempt budget is
preserved on an outage, and expected segment counts cannot bypass cooldown.
