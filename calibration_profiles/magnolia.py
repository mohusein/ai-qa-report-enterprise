"""Magnolia/MOR Green calibration sourced from the approved IR_MAG handout."""
from .base import Profile, coaching, critical


def required(cid, description, rule, points, conditional=None):
    return critical(cid, description, rule, conditional, points, approved_auto_fail=True)


PROFILE = Profile("MAGNOLIA", "IR_MAG_Handout 10-22-25 9 (1).pptx",
                  "magnolia-green-2026.08-v2", (
    required("MAG-INTRO-FULL-NAME", "Spoken agent first and last name", "Opening contains the spoken full name; metadata is not speech evidence.", 4),
    required("MAG-INTRO-COMPANY", "Magnolia Bank identification", "Opening identifies Magnolia Bank.", 3),
    required("MAG-INTRO-RECORDED-LINE", "Recorded-line disclosure", "Opening discloses that the call is recorded.", 3),
    required("MAG-CALLBACK-NUMBER", "Approved callback number", "Provide 833-800-1440; harmless formatting variations pass.", 5),
    required("MAG-LOAN-TYPE", "Loan type", "Obtain VA, FHA, Conventional, or none/unknown.", 3),
    required("MAG-PROPERTY-TYPE", "Property type and eligibility", "Obtain and accurately classify property type; fail a knowingly transferred investment/non-primary, listed, forbearance, modification, short-sale, deferment, reverse-mortgage, disqualifying-lien, recent-bankruptcy, or active-refinance lead.", 3),
    required("MAG-PRIMARY-RESIDENCE", "Primary residence", "Confirm this is the homeowner's primary residence.", 3),
    required("MAG-SIX-PAYMENTS", "Six current-loan payments", "Confirm at least six payments on the current loan.", 3),
    required("MAG-LATE-PAYMENTS", "Late mortgage payments", "Ask about 30+ day late payments in the last year.", 3),
    required("MAG-BANKRUPTCY", "Bankruptcy or foreclosure", "Ask about the last two years and discharge timing when applicable.", 3),
    required("MAG-EMPLOYMENT", "Employment or qualifying income", "Obtain employment status or qualifying income.", 3),
    required("MAG-LOAN-BALANCE", "Current loan balance", "Obtain a customer-confirmed balance or estimate.", 3),
    required("MAG-HOME-VALUE", "Estimated home value", "Obtain a customer-confirmed estimate.", 3),
    required("MAG-DEBT-AMOUNT", "Non-mortgage debt", "Obtain a customer-confirmed debt estimate.", 2),
    required("MAG-CASHOUT-AMOUNT", "Desired cash-out", "Obtain desired equity/cash-out amount.", 3),
    required("MAG-CREDIT-SCORE", "Estimated credit score", "Obtain a customer-confirmed estimate or range.", 3),
    required("MAG-VA-VETERAN", "VA military status", "Confirm homeowner/spouse military service.", 0, "Only for VA or military-relevant paths."),
    required("MAG-VA-DISABILITY", "VA disability", "Ask whether service resulted in disability.", 0, "Only when the configured VA path requires it; never FHA/Conventional."),
    required("MAG-DEBT-BRANCH", "Conditional debt-relief branch", "Ask configured debt questions and rebut cash-out before transitioning.", 0, "Only when eligibility/credit triggers the debt branch."),
    required("MAG-COMPLIANCE-LANGUAGE", "Compliant non-guaranteed language", "Never claim qualified/approved, guarantee benefit/rate, government affiliation, or misrepresent refinancing.", 15),
    coaching("MAG-OBJECTION-HANDLING", "Approved objection handling", "When an objection occurs use at most two approved rebuttals, return to script, and reverify opt-in.", "Only when the homeowner objects.", 10),
    required("MAG-EQUITY-TRANSITION", "Equity-disbursement transition", "State equity disbursement, conditional could-benefit language, and intent to connect a banker.", 5),
    required("MAG-XFER-HANDOFF", "Live XFER warm handoff", "For XFER wait for banker, introduce homeowner, begin conversation, and leave correctly.", 15, "Only for XFER."),
    required("MAG-XFRENA-ATTEMPT", "XFRENA no-answer procedure", "For XFRENA attempt and wait about 60 seconds, then state a 24-48 hour callback; no live banker required.", 15, "Only for XFRENA."),
    required("MAG-DISPOSITION", "Correct transfer disposition", "XFER is live answered; XFRENA is no banker answer.", 5),
    coaching("MAG-TALK-TIME", "Talk time above target", "Use metadata duration; over 600 seconds is coaching only.", points=0),
))
