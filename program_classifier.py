"""Weighted DEBT/VA/MAGVA program classification."""
from __future__ import annotations

import re


PROGRAMS = ("DEBT", "IDRDEBT", "VA", "MAGNOLIA")

# Company introductions and script-unique questions intentionally outweigh
# phrases shared by the VA and Magnolia mortgage scripts.
INDICATORS = {
    "IDRDEBT": (
        (20, r"\biconic\s+debt\s+relief\b", "Iconic Debt Relief"),
    ),
    "DEBT": (
        (10, r"consumer relief group", "Consumer Relief Group"),
        (4, r"debt relief program for .{0,40} residents", "state-resident debt program"),
        (4, r"save\s+40\s*(?:to|[-–])\s*50\s*(?:percent|%)", "save 40 to 50%"),
        (3, r"debt free within\s+24\s*(?:to|[-–])\s*48\s+months", "24–48 months"),
        (3, r"federal tax debt", "federal tax debt"),
        (3, r"unsecured loans?", "unsecured loans"),
        (2, r"how many months behind", "months behind"),
        (2, r"minimum payments?", "minimum payments"),
        (2, r"debt relief program", "debt relief program"),
        (1, r"credit card debt", "credit-card debt"),
    ),
    "VA": (
        (8, r"us home advisors", "US Home Advisors"),
        (4, r"maximize (?:their|your) benefits", "maximize benefits"),
        (5, r"made\s+12\s+payments?", "made 12 payments"),
        (4, r"equity disbursement", "equity disbursement"),
        (3, r"primary residence", "primary residence"),
        (2, r"what type of loan are you in", "loan-type question"),
        (1, r"are you a veteran", "veteran question"),
    ),
    "MAGNOLIA": (
        (8, r"magnolia bank", "Magnolia Bank"),
        (8, r"1[-\s]?833[-\s]?800[-\s]?1440", "unique callback number"),
        (5, r"made\s+6\s+payments?", "made 6 payments"),
        (4, r"did (?:you|you or your spouse).*serve in the military", "client/spouse service"),
        (4, r"service result in disabil", "military-service disability"),
        (4, r"loan balance (?:is )?above\s*\$?100[,\s]?000", "balance above $100,000"),
        (3, r"va,?\s*fha\s*(?:or|/)\s*conventional", "VA/FHA/Conventional"),
        (2, r"access (?:their|your) benefits through one of our mortgage programs", "access mortgage benefits"),
    ),
}

# added idrdebt to METADATA_PROGRAMS
METADATA_PROGRAMS = {
    "idrdebt": "IDRDEBT",
    "idr debt": "IDRDEBT",
    "iconic debt relief": "IDRDEBT",

    "debt": "DEBT",
    "debt relief": "DEBT",
    "consumer relief group": "DEBT",
    "type 29": "DEBT",
    "29": "DEBT",

    "va": "VA",
    "us home advisors": "VA",
    "va approved script 12-1-25": "VA",

    "magnolia": "MAGNOLIA",
    "magva": "MAGNOLIA",
    "magnolia bank": "MAGNOLIA",
    "ir_mag": "MAGNOLIA",
    "ir_mag handout 10-22-25": "MAGNOLIA",
}


def _normalized_metadata_program(metadata: dict) -> str | None:
    for key in (
            "database_program", "calibration_hint", "source_program",
            "primary_program", "program",
            "client", "client_name", "primary_client_name", "campaign_name",
            "campaign", "campaign_id", "list_id", "source_id",
            "vendor_lead_code", "script_src", "src", "script_type",
            "type", "script_name", "recording_source",
    ):
        value = str(metadata.get(key) or "").strip().casefold()
        if value in METADATA_PROGRAMS:
            return METADATA_PROGRAMS[value]
        for label, program in METADATA_PROGRAMS.items():
            if len(label) >= 4 and label in value:
                return program
    if metadata.get("loan_hint_reliable") is True:
        value = str(metadata.get("loan_hint") or metadata.get("filename_loan_hint") or "").strip().casefold()
        return METADATA_PROGRAMS.get(value)
    return None


def _transition_detected(program: str, transcript: str) -> bool:
    if program != "MAGNOLIA":
        return False
    below_600 = bool(re.search(
        r"(?:credit|score).{0,40}(?:below|under|less than)\s*600|"
        r"(?:five|5)\s*hundred(?:\s+and)?\s*\w*", transcript, re.I | re.S
    ))
    for match in re.finditer(r"(?:credit(?: score)?|score).{0,25}?(\d{3})", transcript, re.I | re.S):
        below_600 = below_600 or 300 <= int(match.group(1)) < 600
    debt_transition = bool(re.search(
        r"credit could potentially hold you back|we do have a debt relief program|"
        r"\$?10[,\s]?000 or more in credit card debt", transcript, re.I
    ))
    return below_600 and debt_transition


def classify_program(transcript: str, metadata: dict | None = None) -> dict:
    """Classify a complete call transcript."""
    metadata = metadata or {}
    metadata_program = _normalized_metadata_program(metadata)
    if metadata_program:
        return {
            "detected_program": metadata_program,
            "primary_program": metadata_program,
            "program_confidence": 0.99,
            "classification_status": "confirmed",
            "classification_method": "reliable_metadata",
            "classification_evidence": [f"metadata program={metadata_program}"],
            "transition_detected": _transition_detected(metadata_program, transcript),
            "scores": {program: int(program == metadata_program) for program in PROGRAMS},
        }

    scores = {program: 0 for program in PROGRAMS}
    evidence = {program: [] for program in PROGRAMS}
    for program, indicators in INDICATORS.items():
        for weight, pattern, label in indicators:
            if re.search(pattern, transcript or "", re.I | re.S):
                scores[program] += weight
                evidence[program].append(label)

    ranked = sorted(PROGRAMS, key=lambda program: scores[program], reverse=True)
    winner, runner_up = ranked[0], ranked[1]
    winner_score, runner_score = scores[winner], scores[runner_up]
    confidence = (
        winner_score / (winner_score + runner_score + 2)
        if winner_score else 0.0
    )
    confidence = round(min(1.0, confidence), 2)
    if confidence >= 0.85:
        detected, status = winner, "confirmed"
    elif confidence >= 0.65:
        detected, status = winner, "provisional"
    else:
        detected, status = "UNKNOWN_SCRIPT", "manual_review"

    primary = winner if detected != "UNKNOWN_SCRIPT" else "UNKNOWN_SCRIPT"
    return {
        "detected_program": detected,
        "primary_program": primary,
        "program_confidence": confidence,
        "classification_status": status,
        "classification_method": "weighted_complete_transcript",
        "classification_evidence": evidence[winner],
        "transition_detected": _transition_detected(winner, transcript),
        "scores": scores,
    }
