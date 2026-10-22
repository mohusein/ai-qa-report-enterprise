# Source-bound QA blocker repairs

This change repairs deterministic speaker, quote and DEBT applicability paths.
It does not reset held evaluations, invent reviewed speaker identities, change
rubric weights, or start a recovery job. Production deployment and regrading
remain separate approval-dependent operations.

## Speaker provenance

- Preserve literal boolean `speaker_role_reviewed` through the remote STT
  adapter, its dataclass serialization, canonical segments and grouped input.
  Strings, integers and missing flags do not become human review.
- A partial role map can be completed only when the existing source-name and
  acoustic-cluster proof agrees with every established role. Conflicting staff
  roles, reviewed unknowns, collision exclusions and human reviews retain their
  authority. Contextual role hypotheses remain unauthorized for grading.
- When rebuilding a group for grading/recovery, reapply current source metadata
  separately to each recording's stored acoustic clusters. This makes an agent
  correlation backfill usable without transcribing the recording again. The
  refresh is in memory and records its method in grading metadata; it does not
  rewrite source transcripts or manufacture human review.
- Deterministic email-sequence checks require reviewed supporting turns rather
  than a review flag on every unrelated turn in the recording. Supporting quote
  bounds, source, text, acoustic identity and current source review flags are
  checked again; cached evidence flags cannot override a revoked review.

## Exact quote recovery

- A segment index can anchor a quote that continues across adjacent stored
  segments from the same recording, role and acoustic speaker. Invalid segments,
  source changes and speaker changes cannot be crossed.
- Existing saved source IDs and exact stored bounds can locate a repeated quote.
  Model-supplied roles/review flags are ignored. Invalid anchors cannot fall back
  to a different occurrence. Short replies still require the reviewed exchange
  path. Stored specialized amount/lead-in evidence remains revalidatable.
- Curly and straight apostrophes are treated as punctuation variants; negation
  and all spoken words still have to match. Display-label changes do not erase a
  stable acoustic identity or create a role.

## DEBT conditional branches

Missing branch fields can be recovered from a deliberately narrow set of whole
reviewed questions and explicit adjacent customer answers. Each proof includes
the original turn indexes, source recording, timestamps and question context.
Ambiguous/qualified answers, hypothetical questions, role conflicts, bad timing,
invalid explicit model anchors and conflicting branch answers remain unresolved.
A staff question alone cannot establish a customer branch.

Enrollment also excludes the months-behind question: that question belongs to
the non-enrolled payment branch. Applicability uses the same exclusion function
before reassessment and during final scoring. Already proved exclusions no
longer trigger an unnecessary second model request. Supported failures remain
failures; synthetic end-to-end tests cover both final PASS and final FAIL.

## Validation and limits

Regression cases cover provenance loss, correlation backfill, read-only grouped
recovery, supported local repairs, contradictory branches, fabricated quotes,
stale review flags, cross-recording contamination and replay idempotence.
Synthetic grading responses establish execution and scoring invariants, not
accuracy on real calls.

Read-only sample comparisons did not demonstrate additional recoverable held
criteria or source roles. These repairs must not be represented as having
resolved the production backlog. Calls without independently established
attribution still need better source attribution or reviewed evidence before a
controlled recovery can safely finalize them. No production model requests or
evaluation writes were performed during validation.

Final validation: 973 Python tests passed with three skips in an isolated Linux
container with networking disabled and temporary writable test storage. The
final targeted run passed 230 tests, including both synthetic terminal outcomes.
The 59 relevant Transfer/worker/evidence UI tests, frontend production build,
Docker preview configuration check and frontend-only Docker image build passed.
No application service was started or restarted. An initial read-only-container
run exposed a quote replay regression, which was fixed and covered by the final
passing run; its two test-storage errors were resolved by using temporary test
audio storage. A stalled Windows full run was stopped and superseded by the
complete Linux run.
