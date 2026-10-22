# Reviewed question/reply evidence

Short or repeated replies remain invalid as standalone evidence. A reply may
instead be located using its immediately preceding original-agent question.
This locates spoken evidence; it does not approve a grading decision or infer
what an ambiguous answer means.

The trusted transcript input must mark **both** turns with
`speaker_role_reviewed: true`, following independent audio/role validation.
Never copy this flag from model output or set it from contextual role hints.
The current controlled local harness adds it only after the audio hash and
complete reviewed reference pass `speaker_role_validation.evaluate`.
This change does not create a production role-review approval workflow, alter
saved transcripts, or authorize automated role predictions as reviewed.

The model can provide `turn_index`, `question_turn_index`, and
`question_excerpt` alongside the reply `excerpt`. Indexes are zero-based
positions in the supplied segment array. Both excerpts must match the full
stored turns after the existing spoken-token normalization. The question must
end in `?`, contain at least three tokens, and immediately precede the reply.

Existing excerpt-only output also works when the immediately preceding
evidence entry uniquely locates a question within one stored turn. The server
uses that turn's complete text and its next input index. It never selects a
reply by proximity alone or by the expected answer to a rubric question.

Both paths require known, different acoustic speaker IDs; original-agent to
customer roles; the same nonempty recording provenance; valid audio bounds;
and a non-overlapping gap of at most 15 seconds. A partial, fabricated, stale,
or incorrectly indexed answer stays unresolved. Explicit invalid anchors do
not fall back to global quote matching. A repeated question stays ambiguous.

Returned evidence retains the reply's real bounds, source, and role, plus its
question context and match method. Revalidation checks the original segment
input again. Conditional applicability, omission handling, criterion weights,
and final-result rules are unchanged. Unreviewed calls use existing matching.

Local evaluation 4453: replaying the same two fresh model responses before and
after this matcher reduced pending criteria from 11 to 2. The remaining debt
amount and data-accuracy evidence did not match and stayed unresolved. No
final score or final Pass/Fail was issued. This is a single reviewed-recording
validation, not evidence of population-level automatic speaker-role accuracy.
