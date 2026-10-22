# Live worker/backlog investigation

Read-only inspection on October 22, 2026 at approximately 21:26–21:29 UTC
(14:26–14:29 America/Phoenix). These are point-in-time counts, not a fixed cohort.
No deployments, restarts, unpauses, requeues, database writes, or model requests
were performed by this investigation.

## Service state

- `qa-worker` is running, unpaused, started at 21:06:09 UTC. Its command is
  `python ingestion_worker.py --continuous`. Its mounted release is
  `main-bff56d8-20261022/source`.
  Import inspection confirms `program_calibration.py` is loaded from that
  release: its SHA256 matches the `bff56d8` Git blob and differs from current
  `origin/main`. The recovery fixes merged in PR #120 are therefore not in the
  active calibration module. Newer recovery/canary containers were stopped or
  staged; their existence does not establish a successful worker rollout.
- `qa-vicidial-sync` is running, unpaused, started at 18:14 UTC. Its scheduled
  command uses `--limit 100`. At 21:21 it observed 828 records, downloaded two,
  skipped 826, and reported no connector failures.
- The paused `qa-regrade-controls` container is an older controls API listening
  on port 8508, not the current ingestion worker.
- The inspected user worker unit and system sync timer remain inactive; Docker
  is running the active processing services. Unit state alone is misleading.
- No pause/unpause events for the current worker were returned for the inspected
  interval. Available evidence cannot establish who paused historical workers
  or why. The earlier paused-worker snapshot does not describe current state.

## Two different backlogs

Blue ingestion had 914 eligible queued recordings, all with local paths and
attempts remaining, one transcription and one grading in progress, 1,665
discovered recordings, and 58 download failures. The oldest queued discovery was
September 2; newest discovery was October 22. Configured transcription and
grading concurrency are each **one**, despite code defaults of three. Active
claims had fresh heartbeats. Idle grading-cycle logs do not prove the whole
worker is idle: transcription and grading run in independent slots.

Across all saved evaluations, 2,672 have `final_result=REVIEW_REQUIRED`.
Of these, 2,478 already have `regrade_status=completed`: completing a regrade
does not imply that evidence supports a final binary decision. Held criteria
were classified conservatively from rationale text: 22,039 speaker-related,
6,725 evidence-related, 5,618 branch-related, and 5,322 other. These are criterion
counts, not unique call counts, and coarse tags do not prove a model error.
Even a semantic `supported` finding can be held by a separate evidence or
speaker validation requirement. There were no running regrade jobs in the
status aggregate (12 completed, two stopped, one blue_blocked, one
blue_processed). Ordinary ingestion does not automatically resubmit these
completed evaluations.

These all-source evaluation counts must not be substituted for the separate
Transfer QA source report. Existing recovery design and evidence defects are
documented in `QA_REVIEW_RECOVERY.md`; this change does not bypass its reviewed
speaker evidence, conditional applicability, or selective recovery protections.

## Changes prepared for review

1. Claim eligible recordings by oldest discovery, then ingestion ID, instead of
   newest call date. Continuous new arrivals could indefinitely postpone old
   recordings. Discovery order also handles missing call dates consistently.
   Existing eligibility, retry limits, ownership tokens and database locks stay
   in force. This changes processing priority, not provider capacity.
2. Make `queue_status.py` a read-only snapshot instead of running `init_db()`
   (which can migrate/backfill production data). Report eligible transcription,
   per-source pipeline states and saved decision/regrade states separately.
   Database counts explicitly do not establish service liveness.

## Approval-dependent operational follow-up

Keep the active services unchanged until approval. A controlled deployment can
then verify FIFO claiming on a small batch. Any concurrency increase needs
measured transcription capacity and provider throughput; it is not changed
here. Existing adjudication holds need reviewed evidence or bounded selective
recovery, not a blanket status reset. Download failures and discovered records
remain a separate intake problem; no automatic retry reset is included.

## Validation

Queue regressions exercise continuous arrivals, stable FIFO ties, missing call
dates, duplicate claim prevention, retry eligibility and read-only diagnostics.
The existing worker scale and recovery suites use synthetic providers and
temporary databases; they do not measure production grading accuracy.
The combined queue/worker/scale/Transfer-summary/recovery suite passed 50 tests;
the queue/transcription-state/startup-migration check passed 12 tests (five queue
tests overlap). All used temporary local databases and mocked providers.
The frontend production build, 31 Transfer/worker UI tests, Docker preview
configuration validation, and frontend-only development-image build passed.
No preview or production service was started or restarted.
