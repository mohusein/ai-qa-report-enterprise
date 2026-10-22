# Evidence, budget, and duration recovery follow-up

Branch: `codex/fix-canary-evidence-budget-duration`, based on `origin/main`
at `e8790b3`. Production remains on its prior release. This branch is not approved
for merging, deployment, or a full regrade.

## Changes

- Constrain structured evidence output to mutually exclusive ordinary-segment
  and reviewed-question/reply anchors. Include explicit segment indexes in the
  input. Keep the existing text, timestamp, identity, and ambiguity checks.
- Exclude duplicate word-level timing payloads from model input; retain all
  segment text, bounds, and provenance. Do not truncate conversations.
- Check the remaining request budget before optional evidence repair. Preserve
  the first response and leave unresolved criteria pending when repair cannot
  fit, rather than discarding the response with BudgetExceeded.
- Save per-attempt request/usage accounting on RegradeItems, including failures.
  Record requests with missing provider usage explicitly; never infer zero cost.
  Existing databases need the additive `budget_usage_json TEXT` column via
  the normal database migration before running this branch.
- Recover missing/invalid duration by probing existing local audio, with a
  30-second FFprobe timeout. Never substitute speech duration or dialer duration.
  This does not change stored ingestion metadata.
- At EOF, allow the previous 500 ms tolerance plus one 20 ms Whisper frame.
  Clip such an endpoint to actual audio duration and include the clipping delta
  in combined segment metadata. Reject larger overruns and turns starting past
  EOF. Recording offsets always use actual audio duration.

## Isolated five-call canary, October 22, 2026

The user explicitly approved a private on-server copy of the same five calls,
their linked records/transcripts, existing provider credentials, and read-only
audio mounts. The SQLite test database is isolated from production; no production
grades, routing, workers, ingestion, or transcription services were changed.
Only aggregate results are committed; manifests and source records stay private.

| Outcome | Calls |
| --- | ---: |
| Completed evaluation, REVIEW_REQUIRED | 5 |
| Technical failure | 0 |
| Final PASS/FAIL decision | 0 |
| Budget exhaustion | 0 |
| Missing-duration / timestamp preflight failure | 0 |

All five calls passed duration preflight. Ten provider requests reported 151,748
input tokens and 21,315 output tokens. All five attempt records retained usage.
No mixed anchors occurred in the structured responses. Evidence validation still
reported mismatches on some criteria. No source call contained independently
reviewed speaker turns; one had only unknown speaker roles. These observations
do not establish that every remaining mismatch is caused by speaker provenance.
Short answers must not be promoted into verified evidence by treating inferred
speaker roles as reviewed identities. Further evidence investigation and verified
source provenance remain necessary before this canary can produce final decisions.

**Acceptance: not met.** Processing reliability improved, but no final decisions
were produced. Do not recommend a full regrade or deployment based on this run.

## Regression validation

- Evidence, reviewed-answer, recovery, grouping, audio, and budget regressions
  passed locally; PostgreSQL recovery tests passed against a disposable database.
- Frontend production build passed; 35 evidence/budget UI tests passed.
- Existing Docker UI preview returned HTTP 200 on loopback port 5175. No ingestion
  workers were started for UI validation.
- The broad Python suite found one manual-sync child-process test failure,
  `test_real_child_completes_with_isolated_fake_connector`, also reproduced from
  an unchanged `origin/main` source copy in its own working directory. This is
  not presented as a clean full-suite pass. Windows sandbox socket restrictions
  initially blocked API TestClient startup; the suite was rerun with socket access.
- Final broad run: 933 passed, 3 skipped, 1 deselected (the separately reproduced
  manual-sync failure). Disposable PostgreSQL recovery/budget run: 28 passed.
- The completed isolated canary was stopped. Production frontend and original
  worker remained on the previous revision, `bff56d8`.
