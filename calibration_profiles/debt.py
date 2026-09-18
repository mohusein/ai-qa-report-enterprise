"""Official DEBT type-29 calibration for Consumer Relief Group."""

from .base import Profile, critical


PROFILE_V2 = Profile(
    "DEBT",
    "Consumer Relief Group DEBT Script (type 29)",
    "DEBT-CONSUMER-RELIEF-2026-08-18-v2",
    (
        critical(
            "DEBT_INTRO_IDENTITY",
            "Consumer Relief Group introduction",
            "At the beginning, address the named prospect and identify the agent by name as calling from Consumer Relief Group.",
        ),
        critical(
            "DEBT_RECORDED_LINE",
            "Recorded-line disclosure",
            "State at the beginning that the call is on a recorded line.",
        ),
        critical(
            "DEBT_STATE_PROGRAM_CONTEXT",
            "State-resident program context",
            "Explain that the outreach concerns a debt relief program for residents of the prospect's state.",
        ),
        critical(
            "DEBT_STATE_VERIFIED",
            "Current state verified",
            "Verify that the prospect still lives in the state on file and update VICIdial when needed.",
        ),
        critical(
            "DEBT_SAVINGS_TIMELINE",
            "Program savings and timeline statement",
            "Explain that the program may help qualified people save 40 to 50 percent and become debt free within 24 to 48 months; do not materially guarantee results.",
        ),
        critical(
            "DEBT_CURRENT_ENROLLMENT",
            "Current debt-relief enrollment asked",
            "Ask whether the prospect is currently enrolled in or using a debt relief program.",
        ),
        critical(
            "DEBT_ENROLLED_PROVIDER",
            "Existing provider identified",
            "If currently enrolled, ask which debt relief company the prospect is working with.",
            "Required only when current_enrollment is Yes.",
        ),
        critical(
            "DEBT_COMPARE_INTEREST",
            "Interest in comparing providers",
            "If currently enrolled, ask whether the prospect wants to compare the current service and savings with another debt relief company.",
            "Required only when current_enrollment is Yes.",
        ),
        critical(
            "DEBT_ENROLLED_UNSETTLED_AMOUNT",
            "Unsettled enrolled debt amount",
            "If currently enrolled and interested in comparing, ask how much enrolled debt remains unsettled.",
            "Required only when current_enrollment is Yes and comparison interest is Yes.",
        ),
        critical(
            "DEBT_CREDIT_CARD_AMOUNT",
            "Credit-card debt amount",
            "If not currently enrolled, ask how much credit-card debt the prospect has.",
            "Required only when current_enrollment is No.",
        ),
        critical(
            "DEBT_PAYMENT_STATUS",
            "Minimum-payment status",
            "If not currently enrolled, ask whether the prospect is making minimum payments or is behind.",
            "Required only when current_enrollment is No.",
        ),
        critical(
            "DEBT_MONTHS_BEHIND",
            "Months behind",
            "If the prospect is behind, ask how many months behind they are.",
            "Required only when Monthly_Payments is No/Behind.",
        ),
        critical(
            "DEBT_INCOME",
            "Income verified",
            "If not currently enrolled, verify that the prospect has income.",
            "Required only when current_enrollment is No.",
        ),
        critical(
            "DEBT_EMAIL",
            "Email address requested and captured",
            "After completing the applicable branch, ask for a good email address. Pass when the prospect provides an email address and it is captured accurately. If the agent asks but the prospect does not provide a usable email address, do not invent or infer one; evaluate according to the supported transcript evidence."
        ),
        critical(
            "DEBT_BRANCH_ACCURACY",
            "Conditional script path followed",
            "Follow the script branch supported by the prospect's answers. Do not enter an inapplicable branch, skip to a later qualification path, or continue down a branch after an answer requires a different path. Individual required questions are evaluated by their corresponding criteria and should not independently cause this criterion to fail unless the overall branch selection itself was incorrect.",
        ),
        critical(
            "DEBT_DATA_ACCURACY",
            "Debt and qualification data recorded accurately",
            "Enrollment, provider, debt amounts, payment status, income, state, and email information must match information supported by the prospect's answers. Do not inflate, alter, infer, or invent values that are not established by the transcript or metadata. For non-enrolled prospects, total debt is the supported sum of credit-card and unsecured personal-loan amounts. If a value is unclear or ambiguous, do not substitute an assumed value.",
        ),
        critical(
            "DEBT_DISQUALIFICATION_ACCURACY",
            "Correct qualification or disqualification outcome",
            "Apply the outcome supported by the completed qualification path. Use the fail outcome when the prospect does not qualify and fail1 when an enrolled prospect declines comparison. A prospect who satisfies the applicable qualification requirements may proceed as qualified to the transfer path. Do not disqualify a qualified prospect or proceed as qualified after a disqualifying answer."
        ),
        critical(
            "DEBT_UNSECURED_LOAN_AMOUNT",
            "Unsettled personal-loan amount",
            "If not currently enrolled, ask specifically for unsecured personal-loan debt and clearly exclude collateral-backed mortgage, auto, and solar debt. Asking only about secured loans does not satisfy this criterion.",
            "Required only when current_enrollment is No.",
        ),
    ),
)


PROFILE_V3 = Profile(
    program="DEBT",
    source_name="Consumer Relief Group DEBT Script (type 29)",
    version="DEBT-CONSUMER-RELIEF-2026-08-27-v3",
    criteria=tuple(
        criterion
        for criterion in PROFILE_V2.criteria
        if criterion.criterion_id != "DEBT_SAVINGS_TIMELINE"
    ),
)