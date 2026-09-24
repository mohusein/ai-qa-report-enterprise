"""Official IDRDEBT calibration for Sterling Financial Group."""

from .base import Profile, critical


PROFILE = Profile(
    "IDRDEBT",
    "Sterling Financial Group IDRDEBT Script",
    "IDRDEBT-STERLING-2026-09-21-v1",
    (
        critical(
            "IDRDEBT_INTRO_IDENTITY",
            "Sterling Financial Group introduction",
            "At the beginning, address the named prospect and identify the agent by name as calling from Sterling Financial Group."
        ),
        critical(
            "IDRDEBT_RECORDED_LINE",
            "Recorded-line disclosure",
            "State at the beginning that the call is on a recorded line."
        ),
        critical(
            "IDRDEBT_STATE_PROGRAM_CONTEXT",
            "State-resident program context",
            "Explain that the outreach concerns a debt relief program for residents of the prospect's state."
        ),
        critical(
            "IDRDEBT_STATE_VERIFIED",
            "Current state verified",
            "Verify that the prospect still lives in the state on file and update VICIdial when needed."
        ),
        critical(
            "IDRDEBT_SAVINGS_TIMELINE",
            "Program savings and timeline",
            "Explain that the debt program may help people save 40 to 50 percent on debt and become debt free within 24 to 48 months."
        ),
        critical(
            "IDRDEBT_CURRENT_ENROLLMENT",
            "Current debt-relief enrollment asked",
            "Ask whether the prospect is currently taking advantage of or enrolled in a debt relief program."
        ),
        critical(
            "IDRDEBT_ENROLLED_PROVIDER",
            "Existing provider identified",
            "If currently enrolled, ask which company the prospect is working with.",
            "Required only when current_enrollment is Yes."
        ),
        critical(
            "IDRDEBT_COMPARE_INTEREST",
            "Interest in comparing providers",
            "If currently enrolled, ask whether the prospect is interested in speaking with another debt relief company to compare service and savings.",
            "Required only when current_enrollment is Yes."
        ),
        critical(
            "IDRDEBT_ENROLLED_UNSETTLED_AMOUNT",
            "Unsettled enrolled debt amount",
            "If currently enrolled and continuing through the comparison branch, ask how much enrolled debt has not yet been settled.",
            "Required only when current_enrollment is Yes and comparison interest is Yes."
        ),
        critical(
            "IDRDEBT_CREDIT_CARD_AMOUNT",
            "Credit-card debt amount",
            "Ask the applicable prospect how much credit-card debt they have."
        ),
        critical(
            "IDRDEBT_PAYMENT_STATUS",
            "Minimum-payment status",
            "Ask whether the prospect is currently making minimum payments or is behind."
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
            "Ask whether the prospect has income."
        ),
        critical(
            "IDRDEBT_EMAIL",
            "Email address requested",
            "Ask for a good email address after completing the applicable branch."
        ),
    )
)
