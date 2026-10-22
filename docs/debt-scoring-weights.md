# DEBT scoring weights

Weights introduced in `DEBT-CONSUMER-RELIEF-2026-10-21-v4` remain unchanged in
`DEBT-CONSUMER-RELIEF-2026-10-22-v5`, which adds the owner-approved eligibility
minimum described in [DEBT eligibility policy](DEBT_ELIGIBILITY_POLICY.md).
The user authorized implementing this proposed distribution locally for issue #10 on October 21, 2026. Merge and deployment require separate approval.

The complete profile totals 100 points:

- Introduction: identity 5, recorded-line disclosure 5, state/program context 5.
- Qualification: state verification 5, current enrollment 5, existing provider 5, comparison interest 5, unsettled enrolled debt 5, credit-card debt 5, unsecured personal-loan debt 5, payment status 3, months behind 2.
- Income/contact: income 7, email request 3.
- Accuracy: conditional script path 10, recorded data 15, qualification/disqualification outcome 10.
- Optional savings/timeline wording: 0.

Scores use earned points divided by applicable points. Existing evidence-backed conditional exclusions remain in force; the 100-point profile total is not the denominator for every call. Existing partial-credit behavior, the passing threshold (strictly above 50), supported-source routing, evidence validation, unresolved-speaker safeguards, manual-review holds, and approved auto-fail policy are unchanged. No new DEBT auto-fail rule is introduced.

A controlled non-enrolled example excludes the three enrolled-branch questions and optional timeline wording, leaving 85 applicable points. Failing data accuracy, script-path accuracy, disqualification accuracy, income, and email produces 40/85 = 47.06 (FAIL). Counting those same 14 applicable questions equally would produce 9/14 = 64.29 (PASS). This is synthetic scoring validation, not a measured production pass-rate change or a representative-call audit.

Only new grading operations that load this profile use the new weights. This change does not update saved evaluations, run ingestion workers, or rescore historical calls. Saved evaluation weights and rubric versions remain the source for displaying historical per-question points. Any historical regrading needs a separately reviewed scope.
