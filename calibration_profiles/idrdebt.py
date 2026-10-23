"""Official IDRDEBT calibration for Sterling Financial Group."""

from .base import Profile, critical
from debt_eligibility_policy import MINIMUM_QUALIFYING_DEBT


PROFILE = Profile(
    "IDRDEBT",
    "Sterling Financial Group IDRDEBT Script",
    "IDRDEBT-STERLING-2026-10-23-v3",
    (
        critical(
            "IDRDEBT_INTRO_IDENTITY",
            "Sterling Financial Group introduction",
            "At the beginning, address the named prospect and identify "
            "the agent by name as calling from Sterling Financial Group."
        ),

        critical(
            "IDRDEBT_RECORDED_LINE",
            "Recorded-line disclosure",
            "State at the beginning that the call is on a recorded line."
        ),

        critical(
            "IDRDEBT_STATE_PROGRAM_CONTEXT",
            "State-resident program context",
            "Explain that the outreach concerns a debt relief program "
            "for residents of the prospect's state."
        ),

        critical(
            "IDRDEBT_STATE_VERIFIED",
            "Current state verified",
            "Verify that the prospect still lives in the state on file "
            "and update VICIdial when needed."
        ),

        critical(
            "IDRDEBT_SAVINGS_TIMELINE",
            "Optional program savings and timeline statement",
            "The 24-to-48-month debt-free wording is optional. Missing, "
            "shortened, paraphrased, or differently worded timeline "
            "language must not fail, deduct points, or require review. "
            "Preserve timestamped evidence when the wording is present."
        ),

        critical(
            "IDRDEBT_CURRENT_ENROLLMENT",
            "Current debt-relief enrollment asked",
            "Ask whether the prospect is currently enrolled in or using "
            "a debt relief program."
        ),

        critical(
            "IDRDEBT_ENROLLED_PROVIDER",
            "Existing provider identified",
            "If currently enrolled, ask which debt relief company the "
            "prospect is working with.",
            "Required only when current_enrollment is Yes."
        ),

        critical(
            "IDRDEBT_COMPARE_INTEREST",
            "Interest in comparing providers",
            "If currently enrolled, ask whether the prospect wants to "
            "compare the current service and savings with another debt "
            "relief company. A definite No follows the fail1 outcome.",
            "Required only when current_enrollment is Yes."
        ),

        critical(
            "IDRDEBT_ENROLLED_UNSETTLED_AMOUNT",
            "Unsettled enrolled debt amount",
            "If currently enrolled and interested in comparing, ask how "
            "much enrolled debt remains unsettled.",
            "Required only when current_enrollment is Yes and comparison "
            "interest is Yes."
        ),

        critical(
            "IDRDEBT_CREDIT_CARD_AMOUNT",
            "Credit-card debt amount",
            "If not currently enrolled, ask how much credit-card debt "
            "the prospect has.",
            "Required only when current_enrollment is No."
        ),

        critical(
            "IDRDEBT_UNSECURED_LOAN_AMOUNT",
            "Unsecured personal-loan amount",
            "If not currently enrolled, ask for unsecured personal-loan "
            "debt and clearly exclude collateral-backed mortgage, auto, "
            "and solar debt.",
            "Required only when current_enrollment is No."
        ),

        critical(
            "IDRDEBT_PAYMENT_STATUS",
            "Minimum-payment status",
            "If not currently enrolled, ask whether the prospect is "
            "making minimum payments or is behind.",
            "Required only when current_enrollment is No."
        ),

        critical(
            "IDRDEBT_MONTHS_BEHIND",
            "Months behind",
            "If the prospect is behind, ask how many months behind they are.",
            "Required only when Monthly_Payments is No/Behind."
        ),

        critical(
            "IDRDEBT_INCOME",
            "Income verified",
            "If not currently enrolled, verify that the prospect has income.",
            "Required only when current_enrollment is No."
        ),

        critical(
            "IDRDEBT_EMAIL",
            "Email address requested",
            "Ask for a good email address after completing the applicable branch."
        ),

        critical(
            "IDRDEBT_BRANCH_ACCURACY",
            "Conditional script path followed",
            "Follow the current-enrollment, comparison-interest, "
            "payment-status, and months-behind skip paths without asking "
            "inapplicable questions or omitting applicable ones."
        ),

        critical(
            "IDRDEBT_DATA_ACCURACY",
            "Debt and qualification data recorded accurately",
            "Do not inflate, alter, or invent enrollment, provider, debt, "
            "payment, income, state, or email information. Approximate, "
            "changing, or ranged debt amounts from $10,000 through $20,000 "
            "are acceptable and pass this criterion; fluctuation within "
            "that inclusive range is not an inconsistency. For non-enrolled "
            "prospects, evaluate the remaining applicable qualification "
            "information normally. The optional 24-to-48-month wording is "
            "not part of this accuracy decision."
        ),

        critical(
            "IDRDEBT_DISQUALIFICATION_ACCURACY",
            "Correct disqualification outcome",
            f"Eligible unsecured debt of ${MINIMUM_QUALIFYING_DEBT:,.0f} or more meets the owner-approved inclusive minimum. "
            "Retain the existing unsecured-debt exclusions and enrollment/comparison branches. "
            "An agent eligibility claim alone is not proof of the customer's amount or branch. "
            "Use the fail outcome when the prospect does not qualify and "
            "fail1 when an enrolled prospect declines comparison; do not "
            "proceed as qualified after a disqualifying answer."
        ),
    )
)
