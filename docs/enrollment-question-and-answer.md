# Enrollment enquiry and customer enrollment are separate decisions

`DEBT_CURRENT_ENROLLMENT` measures whether the agent asked about present
debt-relief enrollment. A source-authorized agent question can receive full
question credit even when the customer answer is missing or unresolved. The
independent `enrollment_question_asked` rule retains the prior model decision
and records any credit adjustment. Invalid original point conflicts remain
under review. It never assigns customer roles or changes source transcripts.
If an independently verified question repairs an omission decision, the resolved
omission warning is removed from the passing result and retained with the prior
decision's evidence-validation diagnostics.
Repeated scoring preserves that original repair audit rather than replacing it
with the later passing decision. A new explicit adjudication remains a separate
decision with its own provenance.
Questions split across up to eight adjacent same-source agent turns use the
existing indexed-span validator. Every contributing turn must be authorized;
known clock gaps greater than fifteen seconds cannot be joined into a question.

`branch_answers.current_enrollment` separately controls applicability. Exact
customer statements about present enrollment can establish yes or no. A
source-authorized customer describing an existing program that has not started
payments can establish yes when responding to an adjacent question about the
unsettled balance in their program. Both turns must have distinct agent/customer
voices and matching source identities. Real clock gaps must remain bounded;
missing clocks alone do not invalidate an adjacent source exchange. Bare short
answers continue through the independently reviewed exchange gate.
Those reviewed short answers also participate in contradiction checks alongside
longer statements, regardless of which answer the model selected or whether it
supplied an answer at all. Unreviewed or source-invalid short replies cannot
manufacture a conflicting customer fact.
The reviewed reply gate also accepts a complete question spanning up to eight
same-source agent turns immediately before the reply. Every question part must
be reviewed and source-authorized, with bounded clock gaps. The full question
and its original source indexes remain attached to the reply and survive
revalidation; split questions cannot hide contradictory customer answers.

The contextual fallback resolves unknown or missing enrollment answers using
stored customer facts. It cannot replace an explicitly declared answer whose
citations fail validation, erase malformed citations, or resolve conflicting
customer statements. Accepted model answers are also checked against conflicting
customer context. Customer clarification questions and qualifications in the complete source
sentence cannot be turned into enrollment facts by selecting a shorter quote.
Complete unqualified sentences remain usable within longer or split source
turns, and contradictory source statements remain unresolved. Future intent,
historical enrollment, staff assumptions, script progression, and transfers do
not establish current enrollment. Unknown
or explicitly unauthorized roles remain unresolved.

Conditional questions and path accuracy use the established customer answer,
not the question credit. When enrollment remains unknown, those decisions stay
pending even if the agent earned all five question points. Other unresolved
criteria still suppress the overall numeric grade. This does not rewrite saved
evaluations; historical adjudications require their separate source/history
workflow. Calibration weights and version are unchanged.
