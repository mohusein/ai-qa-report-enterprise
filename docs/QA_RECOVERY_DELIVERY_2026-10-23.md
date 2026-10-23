# QA recovery delivery, October 23, 2026

The implementation is ready for code review. **Backlog recovery has not met its
acceptance gate.** The isolated DEBT/IDRDEBT pilot completed two regrades, both
still requiring review. No new automatic final decisions were produced, no
production evaluations were changed, and no merge or deployment occurred.

VA is excluded from further processing and the target outcome counts below.
Three VA attempts occurred before that instruction arrived; they remain in
private audit history and are not counted as recovery outcomes. Future manifests
must use `--exclude-program VA`.

## Population and the reported 506

The source was a consistent, read-only snapshot of the QA service running source
revision `788a036`. Its frozen transfer cohort has 3,420 unique evaluated call
groups. Excluding 659 VA calls leaves **2,761 calls** in scope. The scoped identity
hash is `de450a1fee8a6c73e16f7e3371f937e7d6f27d1666cbeab1bf0684dd668c924c`;
the parent hash is `c00ab6a63ad8c7c4a0aca74b74c5177a3f11fe6c29a39c6f5432baa3ca6162f5`.

| Unique in-scope outcome | Before | After isolated pilot |
| --- | ---: | ---: |
| Saved automatic PASS | 529 | 529 |
| Saved automatic FAIL | 28 | 28 |
| Awaiting Manual Review | 2,182 | 2,182 |
| Manually finalized, including two historical fixtures | 13 | 13 |
| Non-gradable | 9 | 9 |
| Total | 2,761 | 2,761 |

The 557 saved automatic finals include **257 historical results with unresolved
criteria**; only 300 have complete criterion classifications. Neither count is
an independently measured accuracy result. Historical majority/bounds policies
must not be silently relabeled as current approved scoring.

The number 506 is not reproduced by this current snapshot. The original report's
timestamp, filters and projection were not supplied, so an exact historical
506-row accounting cannot be claimed. Repository scale tests and this snapshot
show no 506-call processing ceiling. Saved evaluation outcomes, Transfer QA
identity/provenance projections, individual recordings and ingestion queues
are different populations.

For the whole pipeline, including excluded programs, the snapshot contains
6,421 recordings, 3,421 groups and 3,422 evaluations. There are 2,996 ungrouped
recordings, one transfer group without an evaluation, and two evaluations outside
the authoritative transfer population. Recording stages reconcile as follows:

| Recording stage | Rows |
| --- | ---: |
| Completed processing | 3,424 |
| Discovered | 1,816 |
| Queued | 800 |
| Download failed | 94 |
| Excluded non-transfer | 283 |
| Disposition unresolved | 2 |
| Grading | 1 |
| Transcribing | 1 |
| Total | 6,421 |

These are snapshot observations of other operators' services, not work executed
by this branch. No ingestion worker was started for UI validation.

## Implemented corrections

- Preserve negation while normalizing typographic apostrophes. Require actual
  customer branch meaning, complete source statements and non-contradictory
  question/reply evidence. Reviewed identity alone cannot turn a No into a Yes.
- Keep original speaker authority, source IDs, quotes, timing checks and
  duplicate ambiguity. Infer no reviewed roles and fabricate no missing speech.
- Remove redundant per-word arrays from model input while retaining complete
  source turns. Refuse oversize input; do not truncate the conversation.
- Preserve the first usable result if optional repair cannot fit the budget;
  record each completed response's usage before parsing, including invalid JSON.
- Preserve the first supplied criterion decision and evidence before a branch
  hold, including repeated holds. Lost historical model statuses remain unknown.
- Recover missing duration only from existing audio using bounded FFprobe.
  Clip only the existing 500 ms EOF tolerance plus one 20 ms Whisper frame,
  recording the delta; larger overruns remain errors.
- Separate terminal exhausted quota from transient rate limits. Honor
  Retry-After and exponential cooldown. Check observed provider blocks before
  claiming an item so unsent requests do not consume its attempt allowance.
- Disable SDK retries in bounded runs; retain known tokens and explicitly count
  missing usage. Dollar costs remain unknown without approved price configuration.
- Hash selection, scope exclusions, budgets, saved evaluations and every source
  recording input. Use indexed source selection and recheck identities, routing,
  approved rubric versions, leases and manual decisions before publication.
- Preserve versioned original grades, append terminal attempt and repair audits,
  enforce complete criterion coverage for finals, and protect selective rollback
  against later scalar, source or human edits.
- Validate storage before paid requests. A missing migration pauses controlled
  work with zero claims. An explicit, evidenced schema repair can reuse only the
  remaining allowance of the same job; it cannot reset attempts or replay a
  published replacement.
- Reconcile whole-pipeline counts alongside the frozen transfer denominator.
  Classify saved semantic codes directly and retain unknown cases explicitly.
  Pilot acceptance counts only unchanged results actually published by its jobs,
  with independent reference review required for every pilot final decision.

## Pilot, costs and rollback

The initial plan was stratified across VA, DEBT and IDRDEBT before VA exclusion.
A separately bounded provider check succeeded using nine input and four output
tokens. It established request availability at that moment, not account balance
or future capacity. No second capacity probe was made.

The isolated database was created before the last audit-column migration, so
first-attempt publication failed. Original grades and failed-attempt usage were
preserved. The missing column was applied only to the isolated database. Two
immutable correction records identify that gap and requeue only DEBT/IDRDEBT
within their original two-attempt ceiling. The new storage preflight prevents
this failure from spending requests on a later run.

| In-scope pilot measurement | Result |
| --- | ---: |
| Unique calls regraded and saved | 2 |
| Final item failures after repair | 0 |
| Initial storage-failure attempts retained | 2 |
| New automatic final decisions | 0 |
| Still REVIEW_REQUIRED | 2 |
| Provider requests, including failed publication attempts | 8 |
| Reported input / output tokens | 110,462 / 11,563 |
| Requests missing usage | 0 |
| Active attempt processing | 67.89 seconds |
| Unique regrades per active minute | 1.77 |
| Wall time including diagnosis and schema repair | 555.90 seconds |

Rates from two calls are not a steady-state throughput estimate. The DEBT call's
unresolved criteria changed from eight to twelve; IDRDEBT changed from eight to
five. Both retain branch/evidence-location holds. Independent holdout labels,
false-PASS/false-FAIL rates and critical-error rates remain unmeasured.

Read-only source diagnostics found no established customer/homeowner role in
either pilot: DEBT has 33 agent and 29 unknown turns; IDRDEBT has 19 agent and 20
unknown turns. Neither has independently reviewed role turns. Contextual role
hypotheses remain unauthorized. Offline replay of the saved evidence reproduced
the same twelve and five holds. Three citations span adjacent source segments
despite explicit single-segment indexes; citation repair alone cannot resolve
the independent role blockers. No unsupported customer role was introduced.

Rollback was executed on a separate clone of the completed pilot database:
two exact original evaluation rows were restored, a second rollback restored
zero rows, and all seven original job attempts and both repair records remained.
The actual candidate database retains its results for inspection.

## Exact remaining exceptions

The private `recovery-report-excluding-VA.private.json` contains every in-scope
exception's hashed call identity, evaluation ID, criterion IDs, normalized reason
codes, source/rule fingerprints and required next action. The source export,
manifests, SQLite databases, provider outputs and call-level report stay outside
Git under ignored private artifacts.

| Outstanding review action | Unique calls |
| --- | ---: |
| Original approved historical rubric unavailable/inconsistent | 2,015 |
| Matching rubric available; deferred because pilot did not pass | 158 |
| Completed scoped pilot; evidence still requires review | 2 |
| Unsupported/missing authoritative program route | 6 |
| Missing source transcript | 1 |
| Total awaiting Manual Review | 2,182 |

Separately, thirteen human decisions and nine non-gradable outcomes are preserved.
The screening pool of 160 same-version calls includes the two pilot calls; it
is not a certified automatically recoverable backlog. Historical rules must be
restored with their original approved behavior before those calls are regraded.

Saved reason categories overlap. Before the pilot, in-scope DEBT semantic holds
included 1,016 incorrect-rule-application codes, 351 unsupported-applicability,
161 missing-evidence, 146 uncertainty, 33 unrelated-evidence and 27 wrong-speaker
codes. These are stored review assertions, not proof that a software fix can
resolve them. Residual unclassified reasons remain visible, rather than being
converted into passes or exclusions.

No business-rule change is proposed. Needed evidence is the original approved
historical rule implementation and independently adjudicated source examples;
business-owner input is needed only if their authority/effective mapping cannot
be established or a rule change is requested. No broad regrade should proceed
on model agreement alone.

## Validation and controlled operation

The frontend production build and all 201 JavaScript tests passed. The
frontend-only Docker build and `compose.ui-dev.yaml` preview served HTTP 200 on
loopback port 5176; its proxied health endpoint returned
`database_read_only=true`. No API, database or ingestion service was started by
that preview project. Existing local preview services were preserved.

The schema/scope/budget/audio focused run passed 107 tests. The final combined
evidence/recovery/audio run passed 161 tests with one PostgreSQL-only skip;
PostgreSQL recovery/timestamp integration passed 74 tests on a disposable
internal network, including repeatable upgrade from the prior schema.
A no-network Linux broad suite passed 1,164 tests with three skips. The later
branch-hold audit preservation change passed its 202-test focused regression run.
Windows API TestClient sandbox stalls were not counted as successful tests.

Planning remains read-only and does not make provider requests:

```sh
python review_backlog.py --output /secure/recovery/baseline.json
python review_recovery.py plan --baseline /secure/recovery/baseline.json --output /secure/recovery/pilot.json --max-calls 5 --exclude-program VA
```

Apply `deployment/migrations/20261023_review_recovery.sql` to PostgreSQL before
creating/running a job. It adds recovery metadata only and can be rerun safely;
inspect `recovery_schema_missing` rather than running unrelated production
startup backfills as diagnostics. Creation starts paused. Preserve the manifest,
use explicit job IDs, and monitor item states, quota, audit coverage and budgets.
Do not create new jobs or reset attempts to evade a failed pilot or spending cap.

After an accepted pilot, a separately bounded manifest may be reviewed for
expansion. Complete or stop the controlled job before selective rollback:
`python review_recovery.py rollback --job JOB_ID`. Retain both history versions.
Merge and production deployment still require the user's explicit approval.
