# DEBT email and disqualification decisions

These checks enforce DEBT rule boundaries on independently reviewed complete
transcripts. Points, pass threshold, approved auto-fail rules, omissions policy,
and historical grades remain unchanged. The subsequently approved minimum is
versioned separately in profile v5 and documented below.

## Email: requested, not collected

The approved criterion says to ask for a good email address after the applicable
qualification branch. A prospect declining to provide one is not a failure to
ask and does not by itself justify partial credit.

A local deterministic check can confirm Pass only when:

- The complete input has valid timestamp bounds and independently reviewed roles.
- The original model evidence has already passed timestamp/quote validation.
- One unambiguous original-agent email request is located in the source.
- Verified branch answers select the applicable path.
- All required preceding branch criteria passed with timestamped evidence from
  the same recording, ending before the email request.

Unknown branch answers, missing required questions, wrong source identity, and
incorrect order remain unresolved. An absent, ambiguous, negated, unreviewed or
fabricated request cannot acquire a Pass through this check. The original model
decision is retained separately alongside the rule-check result.

## Disqualification: evidence of a claim is not evidence of eligibility

The profile defines a comparison-refusal outcome for a prospect already enrolled
in a debt program. General disinterest from a non-enrolled prospect does not
establish that branch condition. The agent saying the prospect is eligible is
also not proof that qualification or disqualification was handled correctly.

When a reviewed decision relies only on an original-agent eligibility assertion,
it is consistently sent to review regardless of whether the model called it
Pass, Partial, or Fail. The quote stays available as evidence of what was said,
while the semantic rule check is explicitly unresolved. An independently
established enrolled/comparison-refusal outcome and decisions with customer
disqualification evidence are not cleared by this guard.

This does not create eligibility thresholds or infer that no disqualifier exists
because the call proceeded. To approve the remaining decision, establish the
applicable approved qualification rule and corresponding customer evidence.

The owner subsequently supplied the inclusive $10,000 minimum on October 22.
Profile v5 can use the narrow reviewed-customer amount proof documented in
[DEBT eligibility policy](DEBT_ELIGIBILITY_POLICY.md). Unsupported claim-only
decisions still require review when that proof or another approved basis is
missing; the agent's assertion alone never approves qualification.

## Local evaluation 4453

Both existing captured model responses were replayed offline against the same
independently reviewed source. Both now produce 12 Pass, 5 Not applicable, and
1 Review required: email Pass; disqualification review with no numeric score.
The debt amount and data-accuracy evidence remain verified. The prior 98.19
versus 84.34 score discrepancy is no longer emitted as a final decision.

These are offline replay results, not new production grades. No new model
requests, production database writes, regrades, or deployments are performed.

Those results describe v4 before the owner clarified the amount rule. With the
approved v5 minimum, both local 4453 replays resolve the remaining disqualification
review and produce 13 Pass / 5 Not applicable, 100% QA Pass. Saved production
grades remain unchanged.
