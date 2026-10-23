# Local transcript evidence replay

`scripts/regrade_optional_timestamps_local.py` reads an exported JSON snapshot
containing `evaluations`, `recordings` and `reviews`, and writes a new local
SQLite database plus JSON summaries. It has no network or deployment code.

Pass `--source`, a new `--output` directory and `--grader-root` pointing to the
implementation checkout on `codex/optional-timestamps-transcript-credit`.
Existing output directories are rejected to preserve previous runs.

Only preserved model decisions with their original quotes can be recovered.
Semantic vetoes, unresolved branches and human reviews are retained. Missing
quotes or a prior model decision of `review_required` are not converted into
passes from rationale prose. This is evidence revalidation, not a new model
assessment of uncertain meaning.

Each changed evaluation has an exact original snapshot in `GradeHistory`.
Partial credit remains partial unless a verified complete income exchange proves
the full income requirement was met; its previous credit is retained in the audit.
Final outcomes use the existing score rules.
Other unresolved criteria continue to block an overall numeric score while
recovered criteria retain their earned points.

Private transcripts, snapshots, SQLite outputs and call-level results belong
outside tracked source files. Applying local results to any shared environment
is a separate operation requiring deployment approval.
