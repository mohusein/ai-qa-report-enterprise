# Optional audio timestamps

Grading requires exact supporting transcript text. Audio timestamps are optional
navigation metadata. Missing, invalid or out-of-range bounds must not remove
earned credit when the stored text and source context validate the decision.

The evidence validator first checks all stored turns in their original order,
preserving speaker identity, recording boundaries, explicit indexes and whole
question/reply checks. Internal turn coordinates are never returned as audio
timestamps. Valid audio locations retain their seek links; text-only evidence
displays “Transcript verified; timestamp unavailable.”

Version-2 evidence still separates text location from speaker and decision
authority. An unattributed plain transcript can be displayed without gaining
scoring authority. Missing clock metadata alone does not withhold credit from
an otherwise supported, source-attributed decision.

Missing or invented quotes, ambiguous unindexed text, unsupported short replies,
unresolved branches and semantic uncertainty still require review. Neither a
model rationale nor a missing timestamp alone establishes a pass.

A source-verified income question and an unqualified affirmative customer reply
complete `DEBT_INCOME` and earn its full rubric weight. Qualified replies and
unresolved branch or semantic checks do not trigger this correction. The original
earned points are retained in `income_credit_adjustment` for review.

Program grading and repair use this policy, including stored plain transcripts
without segment timing. The standard transfer track uses the same validator.
Existing saved grades require a separate local replay or regrade; this source
change does not update a database or deploy a service.
