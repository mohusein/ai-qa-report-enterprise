# Further local Blue review after the approved deployment

Branch: `codex/review-remaining-170-blue-evidence`, based on deployed main `0e25be471530856b6b992b5f4e54fdac5eadab91`. No changes from this branch were deployed or applied to the production database.

The earlier approved release updated 79 calls, cleared 234 holds and produced five PASS and two FAIL results. Original rows were archived and all prior history retained. This review starts from a fresh post-deployment snapshot of the 170 calls that remained unresolved.

All 170 were reviewed locally, with no technical review failures. Final offline replay clears another 29 criterion holds across 16 calls. Call 7516 reaches PASS at 61.45 under the existing application score threshold; its previously finalized findings remain unchanged. The other 169 calls remain REVIEW_REQUIRED. These results are local only.

## Local changes

- Script-path review can include separately validated customer branch answers alongside a staff-only path citation. Exact source and customer-proof checks are rerun. Missing enrollment/comparison/payment answers retain the hold. Context cannot convert an unverified omission into a failure.
- Explicit first-person statements such as “All my payments are up to date” establish payment state. Questions, staff echoes, tentative statements and qualified/contradictory answers remain unresolved. Source speaker roles are never inferred.
- A new local grade does not inherit the prior production deployment approval. The prior approval is retained as provenance, while the new result is marked local-only.
- The owner confirmed Sterling IDRDEBT uses the same inclusive $10,000 qualifying-debt minimum. Its local profile is v3, preserving the existing Sterling exclusions, questions, enrollment/comparison paths and weights. No additional threshold or disqualifier was invented. See `IDRDEBT_ELIGIBILITY_POLICY.md`.

All 29 Sterling calls were reassessed under that clarification. None reached a new final grade; other unresolved attribution, branch and evidence issues remain. The former missing-minimum policy blocker is resolved locally, not used as a reason to force qualification.

The largest remaining blockers are source speaker roles, customer branch answers, unresolved transcript interpretation and citations that cannot be validated. Holds overlap across calls; the remaining 169 calls were not declared conclusively correct merely because automated review could not resolve them. Additional reliable attribution or source review may resolve more.

## Audit and validation

Private inputs, cached provider responses, and final results are in `artifacts/blue-remaining-170-local-20261023/`. `final-review/local-regraded-calls.private.sqlite` retains every original post-deployment row, original grade, resulting grade, changes and blockers. All 13 review records exported with the snapshot are preserved exactly, including records outside the fixed cohort. No human review was edited. The original input snapshot remains byte-for-byte unchanged, SHA-256 `7d96ecfa464a356997cc612ddf88bd76a665ae562c286acd9cc7806ea897ba68`.

Provider review used the configured grading provider with an empty external DATABASE_URL. Final replay ran with networking disabled, passed SQLite integrity checks, verified original-row/review preservation and retained every historical criterion weight and protected finding. All 259 relevant regression tests passed, including Sterling policy, branch context, customer proof, payment confirmations, source locations, indexed spans and program calibrations. Private transcripts, credentials and databases are excluded from Git.
