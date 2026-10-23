# Source-cited local transcript adjudication

The grading prompt now supplies every criterion's actual points weight. A
positive decision exceeding that weight remains invalid; the repair request
targets that criterion and states the correct bound. Exhausted invalid credit
retains its original status and submitted points in `credit_validation` rather
than discarding the information. Values are never silently clamped.

`score_program_decisions` is the shared final scorer used by model grading and
offline replay. It checks criterion IDs, source quotes, branch applicability,
earned credit and final-score rules. It makes no model requests or database
writes. The caller must identify where supplied decisions originated.

`scripts/replay_local_transcript_review.py` accepts a private source snapshot,
a source-hash-bound review, and a new output directory. Review decisions must
identify the expected pending criterion, unchanged rubric rule, ordered source
turn indexes, explicit earned credit and source-based reasoning. Evidence is
built from the exact stored turns, never from reconstructed quotations.

This is an explicit local transcript adjudication, not an automatic promotion
of unresolved semantic decisions or an independent model assessment. The output
identifies `local-transcript-review` as its decision source. It preserves the
original evaluation in local grade history, preserves speaker provenance and
human review records, and refuses stale source or already resolved targets.
For explicitly adjudicated targets, prior credit diagnostics are archived in
`prior_credit`; stale validation fields are replaced by the new cited decision
and all source, authority, applicability and credit gates run again. This does
not turn revalidation of an old conflict into a new approved award.

Private call snapshots, review decisions, results and SQLite files stay outside
tracked source. Shared-environment updates and deployment remain separate
operations subject to the user's approval.
