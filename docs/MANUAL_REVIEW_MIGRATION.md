# Manual review migration

`CallEvaluations` retains `qa_score` and adds explicit automated/final decision
separation: `automated_score`, `automated_result`, `final_result`,
`review_required`, `reviewed`, `reviewed_by`, `reviewed_at`, `review_reason`, and
`decision_source`. Existing rows are backfilled idempotently during application
startup. Calls already marked `REVIEW_REQUIRED` remain in review.

`EvaluationReviews` remains the immutable review ledger and adds
`previous_result`, `new_result`, `decision_source`, and `request_fingerprint`.
The partial unique index `idx_review_request_fingerprint` makes repeated copies
of the same manual request idempotent.

## Rollback

1. Stop only the web service and restore the pre-deployment source backup.
2. Restore the pre-deployment PostgreSQL dump if manual decisions were made and
   the complete schema/data rollback is intended.
3. If retaining subsequent data, leave the additive columns in place; older
   application versions ignore them. Do not drop the audit table or its new
   columns while manual-review history must be retained.
4. Rebuild and start only the web service, then verify `/health` and the internal
   Nginx route.

The additive migration is safe to run repeatedly. Dropping the new columns is
not recommended because that would destroy manual-decision audit data.
