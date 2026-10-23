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

Revalidating a partial result replays the complete original citation set, not
just its displayable subset. Rejected citations and the location hold survive
until an explicit corrected evidence decision is supplied. Text-only partial
results obey the same rule, including ambiguity across untimed source turns.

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
  A valid fail/zero can receive a separately supported deterministic rule award;
  `rule_credit_adjustment` records the old status/points, new award, rule code and
  unchanged calibration version. This never clears an original invalid-credit
  conflict or inflates otherwise valid partial credit.
- `rubric.score_criteria`: uses the validator's held status, retains located
  quotes and contract metadata, and awards null points for unresolved criteria.
  Legacy transcript-only checks remain a separate compatibility path.
- `engine`: the current standard-transfer scorer also consumes the validator and
  must check credit authority independently of lexical evidence verification.
  Held transfer evidence remains visible with null points. Legacy name/identity
  explanations are separate; transcription/source-role assignment never consumes
  successful criterion-location results.
- `db.save_evaluation`, `timestamp_regrade`, `ingestion.worker`: grading JSON is
  persisted intact and regrade history retains previous grading JSON. No new
  automatic saved-grade repair is introduced. Full provider regrades remain
  explicitly distinct from deterministic location replay.
  Source-bound explicit local adjudication archives prior credit diagnostics
  and submits a new decision only for its validated review targets. Actual role,
  source, branch and scoring checks run again; other criteria keep their holds.
  A provider's targeted reassessment likewise retains previous submissions in
  `model_reassessment_history` while separately recording the new submission.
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
