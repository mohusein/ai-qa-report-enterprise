# QA review backlog: measured baseline and controlled recovery

## Acceptance status

The implementation and isolated recovery tooling are ready for review. **The
95% production automation objective is not yet met or accuracy-validated.** No
production model requests, regrades, merges or deployments were performed for
this branch. Production inspection used read-only transactions and returned
redacted classifications, hashes and aggregate counts, never transcripts.

The frozen cohort contains 3,243 unique evaluated transfer call groups. Its
identity hash is
`82f46086e4feaab3e5f4dca51ea9eb4f2c14a11685458195918afc6b17f8233f`.
Queued recordings are a separate population and never inflate this denominator.
Two historical TEST_ONLY manual fixtures remain explicitly in the denominator.

| Measurement | Initial snapshot, 19:17 UTC | Recheck, 20:39 UTC |
| --- | ---: | ---: |
| Unique cohort calls | 3,243 | 3,243 |
| Saved automatic PASS | 535 | 536 |
| Saved automatic FAIL | 28 | 28 |
| Automatic final decisions under deployed projection | 563 (17.36%) | 564 (17.39%) |
| Awaiting review/repair | 2,654 | 2,653 |
| Manually finalized | 15 | 15 |
| Non-gradable | 11 | 11 |

The one additional final decision occurred under another operator's running
production release, not this candidate. The initial source revision was
`09582ab1ac9eb8faf1afc8ded4fbe4468acab517`; the recheck used
`bff56d8f2dfe177b0a4c9c7ae4f1acf0e4bf6af2`. Current main's reviewed-question,
indexed-amount, contextual-role, email-sequence and flexible-script fixes have
been integrated, preserving their source-role and eligibility safeguards.

The initial Transfer QA report separately returned 502 PASS / 28 FAIL / 530
finalized, with transfer-identity/provenance blockers. That report is a narrower
projection than all saved evaluation decisions; 502 is not an ingestion limit.
Do not add general evaluation PASS totals to the Transfer QA page without its
authoritative transfer bindings and duplicate-call checks.

The recheck's 2,653 unresolved calls comprise 2,648 awaiting adjudication, four
processing-recovery cases and one persistence-repair case. Three cohort rows
lack transcript text; two are already excluded as manual and one remains a
missing-source recovery exception. Two UNKNOWN_SCRIPT calls lack a supported
route. Do not manufacture a mapping from transcript vocabulary.

There are also **257 historical automatic final decisions with unresolved
criteria**, leaving 307 with complete criterion classifications on recheck.
Historical metadata includes majority/bounds scoring policies, distinct from
the current weighted v6 calibration. The audit exposes this distinction and
does not silently rewrite historical policy or present bounds as a new final
score. No score-bounds shortcut was introduced. Proof that every permitted
completion gives the same approved decision has not been established here.

At least 3,081 automatic final decisions would be required for 95% of the fixed
cohort. The screening pool after explicit manual/non-gradable/unsupported/
missing-transcript exclusions is 3,214 (564 final plus 2,650 recovery candidates).
This is a *potentially* gradeable pool, not a certified objectively gradeable
denominator: completeness and speaker identity still need verification.

## Root causes and scope of each correction

The original reason tags were deliberately coarse, derived from stored warning
and rationale text, and overlap: speaker 2,266 calls, excerpt/timestamp 1,680,
branch 1,452, other 1,442, ambiguity 307, omission 263, applicability 251, routing
52 and technical 15. These tags are not proof of semantic error. Exact stored
semantic reason codes and normalized validation codes are tabulated below.

| Finding | Implemented correction | Measured exposure and limits |
| --- | --- | --- |
| Model must repeat a DEBT branch exclusion or a dependent criterion can hold the call | Derive exclusions from validated branch answers; persist the applicability proof | 1,846 recheck review calls have an unresolved enrolled-branch criterion. Only eight have branch as their sole coarse tag; do not claim all 1,846 become final. Unknown branches remain unresolved. |
| Reviewed role provenance is dropped while canonicalizing/grouping and in legacy regrading | Preserve explicit boolean review flags through all three paths; inferred contextual roles remain unauthorized | A structural defect reproduced in isolated end-to-end tests. No reviewed flags are invented. None of 99 sampled saved grading inputs had every turn independently reviewed. |
| Repeated evidence quotes lack source locations; schema/criterion coverage is weak | Strict profile-specific output schema, explicit segment indexes, complete ID validation, one targeted reassessment | Of 218 held-quote criteria in a deterministic 100-call sample, 37 quotes in 14 calls can be located by the candidate validator. This is location recovery, not 14 proven final grades. |
| A retry can replace already valid findings or conflict with established branches | Merge only requested unresolved criteria; conflicting supported branch interpretations remain unknown | Tested with valid, fabricated, missing and contradictory input; no second-model vote is treated as proof. |
| Legacy timestamp jobs can spend requests on reviewed/changed records and publish stale results | Exclude manual decisions, recheck before requests and after row locks, fingerprint source recordings, enforce item/group leases | Tested with a human edit and a recording-evidence edit during the provider call. Both preserve the newer work. |
| Technical failures are mixed with regrade/human-review state | Delayed `retryable_error`, two-attempt ceiling, terminal failure codes, original grade retained | Four processing-only cases in the cohort; no blanket promotion to PASS. |
| Backlog retries lack an immutable scope and aggregate cost controls | Hashed manifest, paused creation, five-call default canary, per-job concurrency one, request/input/output caps, resumable items and selective rollback | Dry-run selects five of 2,650 candidates; 2,645 deferred. Zero production candidates executed. |

The 100-call replay selected review calls by SHA256(group ID) order without
tuning on their speech. One lacked saved input segments. Fourteen of 100 calls
had a locatable held quote; the 95% Wilson interval for that sample proportion
is approximately 8.5%–22.1%. This measures quote-location opportunity only.
1,368 recheck calls carry both speaker and excerpt coarse tags, so correcting a
quote commonly leaves a separate speaker hold. Actual omissions still require
verified applicability and conversation completeness; no broad regex absence
rule or fabricated negative evidence was added.

Trace coverage: ingestion/grouping and pool scale tests exercise durable claims,
timestamps and continuous stage draining; `engine.py` retains shared transport
and existing routing; `program_classifier.py`, `calibration_routing.py` and
`client_resolution.py` retain authoritative metadata routing; rubric and
program scoring retain approved weights and thresholds; evidence and DEBT
validators retain source, role, conditional, eligibility and critical-failure
checks. Persistence, both regrade paths, the deployed projection, API summary
and UI count tests are included. The historical semantic validator's
`incorrect_rule_application` flag is evidence of a hold, not proof that the
human/model judgment was wrong.

## Validation and unmeasured quantities

The integrated full Linux suite passed 913 tests with three skips; additional
targeted audit/recovery tests passed after the final diagnostic changes. The
PostgreSQL recovery integration suite passed 20 tests, including concurrent
consumers, crash recovery, source edits, manual decisions and selective rollback.
All 194 JavaScript tests, the production frontend build and frontend-only Docker
preview build passed. Existing scale tests cover 3,237 streamed calls, 2,000
durable saved evaluations, 5,000 pool tasks and intake beyond 500. Synthetic
provider responses prove execution invariants, not real-call grading accuracy.

Independent held-out labels validated against the candidate: **zero**. Agreement,
false PASS, false FAIL and critical-error rates are unknown. Thirteen real manual
decisions plus two fixtures are not automatically a representative v6 holdout.
`validation_metrics` excludes tuning/model-agreement references, reports sample
sizes and Wilson intervals, and leaves unmeasured rates null. Review independent
audio-bound examples across DEBT, VA, short/noisy calls, handoffs, ambiguous
speakers, omissions, compliance failures and overrides before claiming accuracy.

The production cost ledger had zero records, so zero *recorded* cost is not a
zero-cost estimate. Dollar cost per call is unknown. The bounded runner records
request counts and provider token usage on successful grades; use approved
provider rates to calculate actual cost. A historical sample of 249 completed
regrade items had median 8.27s / p95 21.91s; these are item attempts, exclude
transcription time and cannot establish candidate end-to-end latency. No new
live-provider compatibility, latency or accuracy result is claimed.

## Exact recovery procedure, after explicit approval

Run these commands in the approved release environment using its existing
secret configuration. Keep all snapshots/manifests/history outside Git. Capture
the approved candidate commit, current deployed revision, original container
names, worker networks and rollback revision before deployment. Retain the
existing production release (observed `bff56d8...`) as the rollback target;
recheck it at execution time because other programmers are deploying.

Apply only the three additive PostgreSQL job-metadata migrations before starting
a new runner; do not run unrelated startup backfills as a diagnostic:

```sql
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS expected_grading_sha256 TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS result_grading_sha256 TEXT;
ALTER TABLE RegradeItems ADD COLUMN IF NOT EXISTS lease_token TEXT;
```

Read-only measurements and planning:

```sh
python review_backlog.py --output /secure/recovery/baseline.json
python review_recovery.py plan --baseline /secure/recovery/baseline.json --output /secure/recovery/canary.json --max-calls 5
```

For this investigation use the existing private frozen cohort as `--cohort`
rather than including new arrivals. The CLI refuses missing/changed call
identities and refuses overwriting snapshot files. Planning never writes the
database or contacts a model. The five-call plan allows at most 30 provider
requests across retries, concurrency one, 120s per request with SDK retries
disabled, output capped at 4,096 tokens, and 200,000 input-byte/output-reservation
units per attempt (2,000,000 across the canary). Units are a resource ceiling,
not a dollar estimate. Budget exhaustion is terminal and preserves the old grade.

Creation and processing are separate approved write/paid-processing actions:

```sh
python review_recovery.py create --manifest /secure/recovery/canary.json
python review_recovery.py status --job JOB_ID
python review_recovery.py resume --job JOB_ID
python review_recovery.py run --job JOB_ID
```

Creation is idempotent and initially paused; an existing manifest returns its
existing job. A stopped job is not silently restarted. Existing running/paused
jobs must be explicitly resolved first. Regrade consumers enforce the same job
lease and budgets, including ingestion's regrade thread. Historical Red/VA may
appear in the cohort; regrading those saved calls does not enable Red ingestion.
No source dialer, worker, transcription service or stop gate is resumed by this
tool. The normal ingestion pipeline remains separately controlled.

Transient connection/rate/server failures wait at least 60 seconds and stop
after two item attempts. Restart the same runner/job after an interruption; a
30-minute expired lease is reclaimable with a new token. Lost tokens cannot
publish. Do not reset attempts or create repeated jobs to bypass budgets.

```sh
python review_recovery.py pause --job JOB_ID
python review_recovery.py stop --job JOB_ID
python review_backlog.py --cohort /secure/recovery/baseline.json --output /secure/recovery/after-canary.json
```

Pause/stop prevents new claims. An already active call may finish; stop cancels
queued and retry-wait items without deleting saved results. The fixed-cohort
comparison reports coverage and exceptions without dropping exclusions. Attach
trusted held-out references and measure false decisions before approving a
larger plan. Generate a separate explicitly approved backfill manifest with its
own call/request ceiling; 95% is an acceptance goal, never permission to weaken
roles or mark unresolved criteria not applicable.

Rollback after stopping/completing the controlled job:

```sh
python review_recovery.py rollback --job JOB_ID
```

Rollback restores only unchanged automatic evaluations written by that job,
retains both old and recovery snapshots, and is idempotent. Manual decisions,
later grading edits, changed recordings and active groups are skipped with reason
counts. Reverting a release does not itself revert saved grades. Never restore a
whole database over another programmer's later work to undo this canary.

Deployment and a five-call paid canary require explicit production approval.
Mass backfill requires a separate decision after the canary's coverage,
independently reviewed accuracy, exception reasons and measured cost are known.

## Aggregate breakdown at the fixed-cohort recheck

### Program and decision

| Category | Calls |
| --- | ---: |
| DEBT / REVIEW_REQUIRED | 2009 |
| VA / REVIEW_REQUIRED | 642 |
| DEBT / PASS | 525 |
| DEBT / FAIL | 28 |
| VA / PASS | 11 |
| DEBT / MANUAL | 11 |
| DEBT / NON_GRADABLE | 7 |
| VA / NON_GRADABLE | 4 |
| VA / MANUAL | 2 |
| TEST_ONLY / MANUAL | 2 |
| UNKNOWN_SCRIPT / REVIEW_REQUIRED | 2 |

### Source and decision

| Category | Calls |
| --- | ---: |
| vicidial_blue / REVIEW_REQUIRED | 2009 |
| vicidial_red / REVIEW_REQUIRED | 641 |
| vicidial_blue / PASS | 525 |
| vicidial_blue / FAIL | 28 |
| vicidial_blue / MANUAL | 11 |
| vicidial_red / PASS | 9 |
| vicidial_blue / NON_GRADABLE | 7 |
| vicidial_red / NON_GRADABLE | 4 |
| UNKNOWN / REVIEW_REQUIRED | 3 |
| vicidial_red / MANUAL | 2 |
| UNKNOWN / PASS | 2 |
| qa_verification / MANUAL | 2 |

### Pipeline projection stage

| Category | Calls |
| --- | ---: |
| awaiting_adjudication / REVIEW_REQUIRED | 2648 |
| finalized / PASS | 536 |
| finalized / FAIL | 28 |
| finalized / MANUAL | 15 |
| non_gradable / NON_GRADABLE | 11 |
| processing_recovery / REVIEW_REQUIRED | 4 |
| persistence_repair / REVIEW_REQUIRED | 1 |

### Validation codes by program (distinct calls)

| Category | Calls |
| --- | ---: |
| DEBT / other_validation | 1283 |
| DEBT / excerpt_mismatch | 1246 |
| VA / other_validation | 600 |
| DEBT / unknown_speaker_role | 486 |
| VA / excerpt_mismatch | 418 |
| VA / unknown_speaker_role | 317 |
| VA / missing_positive_evidence | 12 |
| DEBT / missing_positive_evidence | 5 |

### Stored semantic reason codes by program (distinct calls)

| Category | Calls |
| --- | ---: |
| DEBT / incorrect_rule_application | 1017 |
| VA / incorrect_rule_application | 589 |
| DEBT / unsupported_applicability | 351 |
| DEBT / missing_evidence | 161 |
| DEBT / unresolved_uncertainty | 146 |
| VA / unresolved_uncertainty | 142 |
| VA / unsupported_applicability | 139 |
| VA / unrelated_evidence | 49 |
| VA / wrong_speaker | 35 |
| DEBT / unrelated_evidence | 33 |
| DEBT / wrong_speaker | 27 |
| VA / missing_evidence | 26 |

### Unresolved criteria by program (distinct calls)

| Category | Calls |
| --- | ---: |
| DEBT / DEBT_INCOME | 1921 |
| DEBT / DEBT_DATA_ACCURACY | 1909 |
| DEBT / DEBT_BRANCH_ACCURACY | 1901 |
| DEBT / DEBT_CREDIT_CARD_AMOUNT | 1894 |
| DEBT / DEBT_PAYMENT_STATUS | 1871 |
| DEBT / DEBT_UNSECURED_LOAN_AMOUNT | 1858 |
| DEBT / DEBT_ENROLLED_PROVIDER | 1843 |
| DEBT / DEBT_ENROLLED_UNSETTLED_AMOUNT | 1842 |
| DEBT / DEBT_COMPARE_INTEREST | 1839 |
| DEBT / DEBT_MONTHS_BEHIND | 1781 |
| DEBT / DEBT_STATE_VERIFIED | 1765 |
| DEBT / DEBT_DISQUALIFICATION_ACCURACY | 1687 |
| DEBT / DEBT_EMAIL | 1365 |
| DEBT / DEBT_INTRO_IDENTITY | 1195 |
| DEBT / DEBT_CURRENT_ENROLLMENT | 1170 |
| DEBT / DEBT_STATE_PROGRAM_CONTEXT | 1127 |
| DEBT / DEBT_RECORDED_LINE | 1093 |
| VA / VA_CUSTOM_INTRO | 627 |
| VA / VA_TRANSFER_DISPOSITION | 621 |
| VA / VA_QUALIFICATION_COMPLETE | 614 |
| VA / VA_ELIGIBLE_TRANSFER | 610 |
| VA / VA_WARM_HANDOFF | 604 |
| VA / VA_MORTGAGE_DISQUALIFIERS | 598 |
| VA / VA_UNCERTAIN_CORRECTED | 554 |
| VA / VA_QUALIFICATION_ACCURACY | 547 |
| VA / VA_SPECIALIST_INTRO | 531 |
| VA / VA_CALLBACK_NUMBER | 524 |
| VA / VA_SPOUSAL_DEBT | 512 |
| VA / VA_TALK_TIME | 500 |
| VA / VA_SCRIPT_REFRESH | 486 |
| VA / VA_VALUE_BUILDING | 472 |
| VA / VA_NO_RATE_PROMISE | 460 |
| VA / VA_DEVALUING_LANGUAGE | 432 |
| VA / VA_REBUTTAL_LIMIT | 430 |
| VA / VA_SCRIPT_RETURN | 427 |
| VA / VA_TRANSFER_CONSENT | 395 |
| VA / VA_REFINANCE_ACCURACY | 391 |
| VA / VA_NO_GOV_AFFILIATION | 382 |
| VA / VA_COMPANY_NAME | 330 |
| VA / VA_RECORDED_LINE | 323 |
| VA / VA_NO_CALLBACK_TRANSFER | 58 |
| DEBT / DEBT_SAVINGS_TIMELINE | 12 |
| VA / VA_DNC | 5 |

### Most frequent overlapping coarse reason sets

| Tags on the same call | Calls |
| --- | ---: |
| excerpt_mismatch, other_unresolved, speaker_unresolved | 400 |
| branch_unresolved, speaker_unresolved | 243 |
| branch_unresolved, excerpt_mismatch, speaker_unresolved | 237 |
| speaker_unresolved | 206 |
| branch_unresolved, excerpt_mismatch, other_unresolved, speaker_unresolved | 178 |
| branch_unresolved, other_unresolved, speaker_unresolved | 177 |
| excerpt_mismatch, speaker_unresolved | 131 |
| ambiguous, excerpt_mismatch, other_unresolved, speaker_unresolved | 122 |
| other_unresolved, speaker_unresolved | 64 |
| applicability_unresolved, branch_unresolved, other_unresolved, speaker_unresolved | 58 |
| branch_unresolved, excerpt_mismatch, other_unresolved | 51 |
| branch_unresolved, excerpt_mismatch | 50 |

A call may appear in multiple criterion/validation/semantic rows; those rows must not be summed as unique calls. Coarse tags use textual classification; exact semantic codes are whitelisted stored values. Snapshot capture: 2026-10-22T20:39:49.018920+00:00. Only aggregate documentation is committed; the call manifest and source material remain private.
