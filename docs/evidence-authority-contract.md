# Evidence and decision contract

`evidence_verified` means every supplied excerpt has a unique valid location in
the supplied stored transcript. It does not verify the model's interpretation,
speaker identity, applicability, or earned points. Partial matches remain in
`evidence` for playback with `evidence_verified=false`; rejected citations are
in `unverified_evidence`. Source roles are never inferred from quoted wording.

New validation emits `evidence_contract_version=2`, `evidence_location_status`
(`located`, `partial`, `missing`), `role_authority_status` (`established`,
`unresolved`), and `decision_support_status` (`unresolved`, `model_decision`,
`rule_verified`).
`model_decision` records a retained model decision, not independent semantic proof;
`rule_verified` identifies a separately supported existing deterministic policy.
Structured `hold_reasons` explain location, role, scoring, branch, coverage and
model uncertainty independently. A review decision never becomes a pass from
revalidation. Source roles/identities and bounds are rebuilt from stored turns;
caller-supplied authority flags are discarded.

Authority includes the nested question and amount contexts used to validate a
reply. An explicit denial on any such source context keeps credit unresolved.
Indexed monetary quotes retain the existing monetary exception; plain numeric
amounts may use the existing independently reviewed amount-context gate. The
short-turn relaxation does not replace those established paths. Context repair
must retain explicit indexes and supplied recording/ingestion constraints.

Consumer audit (prerequisite for indexed short-turn location):

- `program_calibration`: validates locations, then DEBT branches and rules, then
  finalizes credit. The location validator holds unknown roles; branch-dependent
  results are reassessed even if originally pass or excluded. Model output is
  captured before these steps. Prompt weights come from the profile, with the
  existing profile version and source preserved per criterion.
- `debt_branch_evidence`: previously checked only source-question-reply entries
  and accepted an empty filtered list. Every accepted branch now requires a
  meaningful customer answer with distinct authoritative voices and a supported
  question, or the existing independently reviewed exchange gate. Following a
  script is not an answer. Supplied branch verification metadata is ignored.
- `debt_decision_validation`, `debt_eligibility_policy`: existing semantic repairs
  require independently reviewed roles and source-bound exchanges. They also
  require supported role authority; location-only evidence cannot unlock them.
- `criterion_credit` and API `_scorecard_summary`: retain numerical/range/status
  checks and reject unresolved version-2 role/decision contracts. Legacy saved
  records without a contract retain their stored status; historical conflicts
  are not reconstructed. Original model credit is captured before finalization.
  A retained scoring conflict also blocks credit after a semantic rule changes
  the decision; that rule does not erase the original conflict or its values.
- `rubric.score_model_criteria`: uses the validator's held status, retains located
  quotes and contract metadata, and awards null points for unresolved criteria.
  Legacy transcript-only checks remain a separate compatibility path.
- `engine`: legacy transfer/name `evidence_verified` fields are separate semantic
  explanations, not results from `validate_criterion_evidence`; no short-turn
  relaxation enters those speaker-attribution paths. Transcription/source-role
  assignment never consumes successful criterion-location results.
- `db.save_evaluation`, `timestamp_regrade`, `ingestion.worker`: grading JSON is
  persisted intact and regrade history retains previous grading JSON. No new
  automatic saved-grade repair is introduced. Full provider regrades remain
  explicitly distinct from deterministic location replay.
- API evaluation detail: passes grading JSON through while filtering a retired
  empathy criterion; no contract fields are projected away. Scorecard aggregation
  calls the guarded credit helper.
- UI `EvidenceStatus` / recording details: quotes remain playable during review;
  holds are rendered even when quotes exist. Rejected quotes are labelled as
  unverified and have no playback control. Old reviews with located evidence use
  a decision-pending explanation, not a missing-location assertion.

Source matching requires a valid explicit index for a short whole turn, complete
normalized text, valid stored bounds, and immutable ingestion/recording identity.
An explicitly supplied conflicting identity fails. Unindexed short replies still
require the existing context gates; repeated answers cannot float between turns.
Exact location with unknown roles remains displayable and earns no points.

DEBT credit-card amount asks whether the agent **asked** the amount, not whether
the customer supplied a proven balance. Unknown enrollment holds applicability;
it does not establish failure to ask or invalidate an otherwise located question.
Enrollment-independent requirements are not blocked merely by that branch.
