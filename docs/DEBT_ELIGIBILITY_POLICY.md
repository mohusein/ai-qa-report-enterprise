# DEBT eligibility minimum

Policy ID: `debt-minimum-owner-2026-10-22-v1`.
Calibration: `DEBT-CONSUMER-RELIEF-2026-10-22-v5`.

## Authority and meaning

On October 22, 2026, while resolving evaluation 4453 locally, the user supplied
the missing rule: "Anything 10,000 and over qualifies".

Apply an inclusive **$10,000 minimum with no upper limit** to debt counted by
the existing Consumer Relief Group type-29 script. This clarification does not
replace the script's unsecured-debt exclusions, enrolled/comparison-refusal
branch, question requirements, or evidence/role safeguards. It adds no minimum
income, delinquency, state or legacy-handout requirement that the active script
does not define. The older root-level `debt.py` is not the active profile.

The $10,000-to-$20,000 tolerance in `DEBT_DATA_ACCURACY` remains a separate rule
about approximate/ranged amounts. It is neither an eligibility ceiling nor
permission to qualify an ambiguous amount that could be below $10,000.

The profile version changes to v5 to distinguish this eligibility clarification
from v4. All 18 criterion IDs, existing exclusions, individual weights, total
100 points, and the final-score threshold remain unchanged. Release/production
use remains subject to the user's merge and deployment approval. Saved grades
are not migrated or silently recalculated.

## What can now be verified

The deterministic check can resolve the prior agent-claim-only review when:

- The complete source has independently reviewed roles and valid positive bounds.
- The non-enrolled and payment branches have verified answers.
- Applicable enrollment, credit-card amount, unsecured-loan, payment, income,
  months-behind (when applicable), script-path and data-accuracy criteria passed.
- A complete customer numeric credit-card debt answer is tied to the immediately
  preceding reviewed original-agent amount question in the same recording.
- The customer amount is unambiguous, at least $10,000, and matches the credit
  criterion's verified source evidence.

Agent repeats are never added to the customer's balance. Multiple smaller
amounts are not automatically summed, and the highest of conflicting answers
is never selected. Additional unlocated customer amounts or possible debt
corrections keep the result unresolved. Cross-recording evidence, unreviewed
roles, invalid timing, unknown branches and failed/pending prerequisites cannot
acquire a Pass. Existing customer-backed disqualification failures and the
enrolled/no-comparison outcome are not erased by this proof.

Amounts below $10,000 do not automatically become a QA Fail: other eligible
balances or their handling may need review. Aggregation, ranges, other debt
types and unresolved corrections need their own supported evidence; this narrow
proof does not guess their qualification outcome.

## Evaluation 4453 local validation

The reviewed customer states about $15,000 in credit-card debt at 01:28-01:29,
in response to the original agent's amount question at 01:22-01:25. The customer
is not enrolled; the enrolled comparison-refusal branch is inapplicable. The
other applicable qualification and data-accuracy checks pass. Customer speech,
not the agent's eligibility assertion or echo, supplies the amount proof.

Both previously captured model responses were replayed offline with the complete
audio/role reference checked, network disabled and database access prohibited.
Both yield 13 Pass, 5 Not applicable, zero pending criteria, and 100% QA Pass
under v5. The rule check records the approved minimum, no maximum, verified
amount, policy version/source, original model decision and source evidence.

This is a QA calibration result for the reviewed recording, not an enrollment
or lending decision. No new provider request, saved-grade update, historical
regrade, deployment or production write is performed by this validation.
