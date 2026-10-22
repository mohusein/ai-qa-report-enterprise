"""Official DEBT type-29 calibration for Consumer Relief Group."""

from .base import Profile, critical
from debt_eligibility_policy import MINIMUM_QUALIFYING_DEBT


PROFILE = Profile("DEBT", "Consumer Relief Group DEBT Script (type 29)", "DEBT-CONSUMER-RELIEF-2026-10-22-v5", (
    critical("DEBT_INTRO_IDENTITY", "Consumer Relief Group introduction", "At the beginning, address the named prospect and identify the agent by name as calling from Consumer Relief Group.", points=5),
    critical("DEBT_RECORDED_LINE", "Recorded-line disclosure", "State at the beginning that the call is on a recorded line.", points=5),
    critical("DEBT_STATE_PROGRAM_CONTEXT", "State-resident program context", "Explain that the outreach concerns a debt relief program for residents of the prospect's state.", points=5),
    critical("DEBT_STATE_VERIFIED", "Current state verified", "Verify that the prospect still lives in the state on file and update VICIdial when needed.", points=5),
    critical("DEBT_SAVINGS_TIMELINE", "Optional program savings and timeline statement", "The 24-to-48-month debt-free wording is optional. Missing, shortened, paraphrased, or differently worded timeline language must not fail, deduct points, or require review. Preserve timestamped evidence when the wording is present.", points=0),
    critical("DEBT_CURRENT_ENROLLMENT", "Current debt-relief enrollment asked", "Ask whether the prospect is currently enrolled in or using a debt relief program.", points=5),
    critical("DEBT_ENROLLED_PROVIDER", "Existing provider identified", "If currently enrolled, ask which debt relief company the prospect is working with.", "Required only when current_enrollment is Yes.", points=5),
    critical("DEBT_COMPARE_INTEREST", "Interest in comparing providers", "If currently enrolled, ask whether the prospect wants to compare the current service and savings with another debt relief company. A definite No follows the fail1 outcome.", "Required only when current_enrollment is Yes.", points=5),
    critical("DEBT_ENROLLED_UNSETTLED_AMOUNT", "Unsettled enrolled debt amount", "If currently enrolled and interested in comparing, ask how much enrolled debt remains unsettled.", "Required only when current_enrollment is Yes and comparison interest is Yes.", points=5),
    critical("DEBT_CREDIT_CARD_AMOUNT", "Credit-card debt amount", "If not currently enrolled, ask how much credit-card debt the prospect has.", "Required only when current_enrollment is No.", points=5),
    critical("DEBT_UNSECURED_LOAN_AMOUNT", "Unsecured personal-loan amount", "If not currently enrolled, ask for unsecured personal-loan debt and clearly exclude collateral-backed mortgage, auto, and solar debt.", "Required only when current_enrollment is No.", points=5),
    critical("DEBT_PAYMENT_STATUS", "Minimum-payment status", "If not currently enrolled, ask whether the prospect is making minimum payments or is behind.", "Required only when current_enrollment is No.", points=3),
    critical("DEBT_MONTHS_BEHIND", "Months behind", "If the prospect is behind, ask how many months behind they are.", "Required only when Monthly_Payments is No/Behind.", points=2),
    critical("DEBT_INCOME", "Income verified", "If not currently enrolled, verify that the prospect has income.", "Required only when current_enrollment is No.", points=7),
    critical("DEBT_EMAIL", "Email address requested", "Ask for a good email address after completing the applicable branch.", points=3),
    critical("DEBT_BRANCH_ACCURACY", "Conditional script path followed", "Follow the current-enrollment, comparison-interest, payment-status, and months-behind skip paths without asking inapplicable questions or omitting applicable ones.", points=10),
    critical("DEBT_DATA_ACCURACY", "Debt and qualification data recorded accurately", "Do not inflate, alter, or invent enrollment, provider, debt, payment, income, state, or email information. Approximate, changing, or ranged debt amounts from $10,000 through $20,000 are acceptable and pass this criterion; fluctuation within that inclusive range is not an inconsistency. For non-enrolled prospects, evaluate the remaining applicable qualification information normally. The optional 24-to-48-month wording is not part of this accuracy decision.", points=15),
    critical("DEBT_DISQUALIFICATION_ACCURACY", "Correct disqualification outcome", f"Eligible debt of ${MINIMUM_QUALIFYING_DEBT:,.0f} or more meets the owner-approved inclusive minimum, with no upper limit. Keep the script's eligible unsecured-debt exclusions and existing enrollment/comparison branches. Use the fail outcome when the prospect does not qualify and fail1 when an enrolled prospect declines comparison; do not proceed as qualified after a disqualifying answer. An agent eligibility claim alone is not proof of the customer's amount or branch.", points=10),
))
