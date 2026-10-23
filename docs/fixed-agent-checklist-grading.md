# Fixed agent checklist grading

Policy version: `fixed-agent-checklist-v2`.

This replaces the path-dependent transfer scoring introduced in v1 for DEBT
and IDRDEBT. It applies to the transferred calls graded by the ingestion
workflow (`is_transfer`, `transfer_completed`, or XFER status). Non-transfer
historical scoring and other calibration programs retain their own rubrics.

The checklist is fixed for each calibration: introduction, recorded-line
disclosure, state program context, and eleven enquiries (state, enrollment,
existing provider, comparison interest, unsettled debt, credit-card amount,
unsecured loans, payment status, months behind, income, and email).

All eleven enquiries count on every scored call, including both former
enrollment paths and months-behind follow-up. A verified original-agent
question receives full credit even when the customer gives no answer,
refuses, or answers negatively. Asking only some questions cannot exclude
the rest. A reliably absent question earns zero. Customer answers cannot
change this checklist or its denominator.

Existing weights are retained for scored agent actions: DEBT has 65 possible
points; IDRDEBT has 14. The optional savings/timeline statement carries zero
points. Branch accuracy, data accuracy and qualification outcomes also carry
zero checklist points, have explicit not-assessed explanations, and preserve
their prior decisions for audit. They are not marked passed.

The final decision is PASS only when earned / possible is strictly greater
than 50%. Exactly 50% fails. No special all-questions or disclosure veto is
added to that owner-requested weighted threshold. Therefore a call can pass
while omitting questions. Scores retain the exact ratio before the threshold
comparison to avoid rounding a value above 50 to a failing 50.

Source evidence still matters: incomplete recordings are not scored, unclear
agent attribution remains review-required, and customer quotes cannot supply
agent questions/disclosures. A missing-question deduction requires a complete
transcript (explicit completeness, or completed transcript with valid audio)
and a consistently identified agent voice per recording. Unknown customer
roles with different identified voices do not themselves block absence checks.

The saved result separates `agent_performance` from `customer_qualification`.
The latter remains `UNVERIFIED`, `assessed=false`: a checklist PASS never
establishes customer eligibility, income, debt balances or enrollment. Actual
validated branch evidence is retained as observed facts, not as proof of
overall qualification. The QA summary explicitly states these two meanings.

Effective rubric versions and question labels describe enquiry completion;
old saved grades/history are not rewritten. Applying this to existing calls
requires a separately authorized deployment and regrade. This branch itself
does not run workers, deploy, regrade production, or authorize a main merge.
