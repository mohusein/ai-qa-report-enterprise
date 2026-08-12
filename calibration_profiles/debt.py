from .base import Profile, coaching, critical

PROFILE = Profile("DEBT", "Debt Relief Handout 8.6.26", "DEBT-RELIEF-2026-08-06-v1", (
    critical("DEBT_RECORDED_LINE", "Recorded-line disclosure at the beginning", "Agent must give the recorded-line disclosure at the beginning."),
    critical("DEBT_CALLBACK_NUMBER", "Callback number", "Agent must provide the required callback number."),
    critical("DEBT_STATE", "Prospect state verified", "Agent must verify the prospect's state."),
    critical("DEBT_QUALIFICATION_COMPLETE", "Required qualification questions", "Agent must ask every required qualification question."),
    critical("DEBT_CALLBACK_REVERIFY", "Callback criteria re-verified", "Agent must re-verify required criteria during a callback."),
    critical("DEBT_QUALIFICATION_ACCURACY", "Debt and qualification accuracy", "Agent must not inflate or change debt or qualification information."),
    critical("DEBT_NO_BANKRUPTCY_TRANSFER", "Current bankruptcy disqualifier", "Do not transfer someone currently going through bankruptcy."),
    critical("DEBT_NO_CALLBACK_TRANSFER", "Callback request not transferred", "Do not transfer someone who requested a callback."),
    critical("DEBT_PROGRAM_STATEMENT", "Required program statement", "Deliver the required program statement without material changes."),
    critical("DEBT_TRANSFER_CONSENT", "Definite transfer consent", "Obtain a definite yes before transfer."),
    critical("DEBT_TRANSFER_INTRO", "Required prospect introduction", "Introduce the prospect with the required transfer script."),
    critical("DEBT_WARM_HANDOFF", "Agent remains through live handoff", "Remain until prospect and specialist begin speaking."),
    critical("DEBT_PROGRAM_ACCURACY", "Program information is materially accurate", "Do not give materially false program information."),
    critical("DEBT_ELIGIBLE_UNSECURED", "Eligible unsecured debt", "Transfer only eligible unsecured debt; secured mortgage, vehicle, RV, solar-property, home-equity, and HELOC debt does not count."),
    critical("DEBT_SPOUSAL_DEBT", "Spousal-debt requirements", "Primary prospect needs personal eligible card debt; spouse debt requires co-applicant confirmation; spouse-only debt requires speaking to spouse."),
    coaching("DEBT_TALK_TIME", "Talk time exceeds 600 seconds", "Keep talk time at or below 600 seconds when reasonably possible."),
    coaching("DEBT_VALUE_BUILDING", "Weak value building", "Build complete, accurate value before transfer."),
    coaching("DEBT_REBUTTAL_LIMIT", "More than two rebuttals", "Use no more than two rebuttals for one objection."),
    coaching("DEBT_CONSENT_REVERIFY", "Consent not re-verified after final rebuttal", "Re-verify transfer consent after the final rebuttal."),
    coaching("DEBT_APPROXIMATE_CORRECTED", "Approximate answer corrected late", "Clarify approximate answers immediately."),
    coaching("DEBT_REBUTTAL_DELIVERY", "Approved rebuttal delivered imperfectly", "Deliver approved rebuttals accurately."),
    coaching("DEBT_LEAD_ASSIGNED", "Lead-assigned confirmation not checked", "Check the lead-assigned confirmation."),
    coaching("DEBT_TRANSFER_DISPOSITION", "Incorrect transfer disposition", "Use the correct transfer disposition."),
    coaching("DEBT_DEVALUING_LANGUAGE", "Devaluing language", "Avoid language that diminishes the program's value."),
))

