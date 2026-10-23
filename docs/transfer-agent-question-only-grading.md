# Transfer agent question grading

Local branch: `codex/transfer-agent-question-only-grading`.

For DEBT and Sterling IDRDEBT transfers, a located agent qualification
question earns its full existing weight. Customer silence, refusal, negative
answers and incomplete answers do not change question credit. Timestamps
remain optional; source attribution and matching transcript evidence remain
required. State and email enquiries follow the same rule.

An unasked conditional question is not applicable unless another agent
question establishes that script path. Enrolled-provider, comparison and
unsettled-debt questions establish the enrolled path. Credit-card, unsecured
loan, payment-status and income questions establish the unenrolled path.
The months-behind follow-up establishes its own conditional path; an ordinary
current-or-behind question alone does not prove the agent took that follow-up.
Questions actually asked receive credit on either path.

Customer-driven branch, factual accuracy and qualification outcomes are
not applicable to this transfer enquiry score. They do not invent an
eligibility decision or verify a customer fact. Agent identification,
recorded-line disclosure and program context keep their existing rules.
Existing criterion weights remain unchanged; not-applicable criteria are
excluded from the score denominator using the existing scoring rules.

Each replacement decision retains its previous decision. This code performs
no database writes and does not alter original grades or human review history.
Unlocated required questions still need reliable source attribution; complete
attributed source with a missing required question receives zero points.

Non-transfer scoring retains the existing policy. No production deployment,
production regrades, or merge is authorized by this implementation request.
