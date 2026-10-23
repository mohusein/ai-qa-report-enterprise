# Evaluation 7440: proposed canary, not an executed repair

Live identity was rechecked read-only on October 22, 2026. API and worker both
reported `45c8afa382675f49b7894e9f66c16870219850ea`, with matching module hashes
under `/run/qa-release`. Nginx still served that release through port 8557.
Evaluation 7440 remained `REVIEW_REQUIRED`, score null, grading version
`timestamp-evidence-v1`, regraded_at null. This branch has not changed it.

The private local replay uses retained saved citations and saved decisions. It
does not recover original provider decisions or rejected earned-point values.
Before/after records, source-segment digest, deployed/candidate source hashes,
branch outputs and exact citations stay in local private artifacts outside this
branch. No customer transcript, recording, credentials or runtime snapshot is
included in the PR.

Deterministic location replay locates the introduction, loan, income and
qualification evidence lists that previously failed on short turns. All four
stay under review, with null awarded points and unresolved source authority.
The same-voice loan exchange remains the same voice; no customer answer is
created. The introduction's wording and disclosure coverage remain uncertain.
Payment, email and data-accuracy evidence remains located. Original payment and
email point conflicts remain unresolved: adding prompt weights cannot recover
historical values or justify a new award.

Branch revalidation yields unknown enrollment, comparison interest and payment
status. Script progression does not establish enrollment=no. An authorized
complete repair must reassess all criteria, including existing passes and
exclusions. Under the present all-unknown-role source, the five currently passing
criteria would acquire authority holds. The four enrollment/payment-dependent
exclusions would need applicability review. Only the optional zero-point timeline
exclusion is independent of these uncertainties. This would leave the evaluation
under review with no overall numeric score; that is an acceptable canary outcome.
The location-only replay itself does not perform this applicability repair or
claim those dependent exclusions have been updated.

The credit-card rule asks the agent to ask the amount. Its located question is
relevant evidence of that act; an unproven customer balance is a separate issue
for qualification/data accuracy. Its applicability still depends on supported
enrollment. Pipeline regressions separately exercise a supported enrollment=no
case with only the question as credit-card evidence, and an unsupported branch
case where that same question stays located while applicability remains pending.

Proposed authorized canary sequence:

1. Take a fresh read-only snapshot of the exact evaluation, complete segments,
   source references, source hashes and current grade digest. Refuse a repair if
   they change, or if a reviewer has since changed the decision.
2. Produce a proposed grade that retains every original status, rationale,
   citation, branch, earned-point value and calibration provenance. Revalidate
   locations and branches against those exact stored segments; reassess every
   dependent pass/exclusion. Never restore a historical invalid-point decision
   from an inferred full award. Keep review decisions unresolved unless a
   separately supported authorized decision resolves them.
3. Review a per-criterion before/after comparison of location, role authority,
   decision support, applicability, status and points, plus branch changes.
   Keep rubric/calibration version `DEBT-CONSUMER-RELIEF-2026-10-22-v6` and record
   the repair revision/source hashes independently of that calibration version.
4. Only with saved-grade-write approval, insert the full previous evaluation into
   `EvaluationGradeHistory` and save the new grade atomically with the expected
   old grade/source digest checks. Retain an audit record identifying this as
   deterministic revalidation. Rollback restores that history snapshot in a
   separately audited transaction; source transcript and roles are unchanged.
5. Verify persistence, API projection and displayed holds on 7440 before proposing
   any wider historical work. A new provider grade is a separate paid decision,
   requires authorization, and gets its own history entry and provenance.

Targeted audio review may be needed for the introduction, disclosure, enrollment,
debt amount and speaker boundaries. Measure these source gaps before proposing
retranscription. Any role/source correction requires independent provenance and
separate authorization. Do not infer customer debt from the agent's eligibility
claim or consent from a nearby affirmative turn.

Main merge, deployment, paid grading, source correction and saved-grade writes
remain separate approval boundaries. No live mutation is part of this PR.
