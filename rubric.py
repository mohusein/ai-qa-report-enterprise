"""Versioned, deterministic QA scoring rubric.

The language model classifies each criterion and supplies evidence. Python owns
the point calculation so the same classifications always produce the same score.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


RUBRIC_VERSION = "2026.10-weighted-evidence-review"
PROMPT_VERSION = "2026.10-weighted-evidence-review"


@dataclass(frozen=True)
class Criterion:
    key: str
    name: str
    points: int
    description: str
    critical: bool = False
    section: str = ""


CRITERIA = (
    # CONNECT — 10 points
    Criterion(
        "recording_disclosure", "Recording disclosure", 3,
        'When required, agent states that all calls are recorded for quality.',
        True, "Connect",
    ),
    Criterion(
        "client_verification", "Client verification", 3,
        "Agent verifies the client's first and last name.", True, "Connect",
    ),
    Criterion(
        "setting_agenda", "Setting the agenda", 4,
        "Agent explains that they will review the client's goals and available options, "
        "and frames the conversation as finding a customized debt solution.",
        False, "Connect",
    ),

    # LEARN — 20 points
    Criterion(
        "goals", "Client goals", 3,
        "Agent identifies what the client wants to accomplish, such as lowering monthly "
        "payments, saving money, paying faster, or eliminating debt.",
        False, "Learn",
    ),
    Criterion(
        "discovery_questions", "Discovery questions", 4,
        "Agent asks enough open-ended questions to understand the financial situation, "
        "including debt history, account status, use of credit, household help, and current spending.",
        False, "Learn",
    ),
    Criterion(
        "hardship", "Specific hardship", 3,
        "Agent identifies the specific event or cause behind the debt or financial hardship.",
        False, "Learn",
    ),
    Criterion(
        "active_listening", "Active listening", 3,
        "Agent demonstrates active listening and follows up on details shared by the client.",
        False, "Learn",
    ),
    Criterion(
        "empathy", "Empathy", 3,
        "Agent acknowledges the client's hardship and history with appropriate empathy.",
        False, "Learn",
    ),
    Criterion(
        "reflect_back", "Reflect back", 2,
        "Agent accurately summarizes the client's situation and connects it to the need for a solution.",
        False, "Learn",
    ),
    Criterion(
        "co_applicant", "Co-applicant or household debt", 2,
        "Agent asks whether another household member needs help or whether additional household debt exists.",
        False, "Learn",
    ),

    # OPTIONS — 15 points
    Criterion(
        "five_options", "Five debt options", 4,
        "Agent covers minimum payments, a consolidation loan, consumer credit counseling, "
        "bankruptcy, and debt settlement.",
        False, "Options",
    ),
    Criterion(
        "option_knockouts", "Option explanations and knock-outs", 4,
        "Agent explains each option accurately and why unsuitable options may not fit the client.",
        False, "Options",
    ),
    Criterion(
        "personalized_options", "Personalized options", 3,
        "Agent relates each option to the client's hardship, goals, and current financial situation.",
        False, "Options",
    ),
    Criterion(
        "three_benefits", "Three debt-resolution benefits", 4,
        "Agent explains one low monthly program deposit, a significant reduction in what is owed, "
        "and resolution in approximately 24–48 months.",
        False, "Options",
    ),

    # SELL — 45 points
    Criterion(
        "debt_evaluation_link", "Debt evaluation and authorization", 5,
        "Agent sends/completes the debt evaluation, verifies required identity information, "
        "accurately describes the soft credit check, requests authorization to access the credit report, "
        "and waits for confirmation.",
        True, "Sell",
    ),
    Criterion(
        "review_debts", "Review debts", 3,
        "Agent reviews each account and confirms that all applicable debt is included.",
        False, "Sell",
    ),
    Criterion(
        "review_numbers", "Review program numbers", 4,
        "Agent reviews total estimated debt, estimated program length, estimated monthly deposit, "
        "and the personalized savings or benefit.",
        False, "Sell",
    ),
    Criterion(
        "estimates_language", "Estimates language", 4,
        'Agent presents payments and terms as estimates using words such as "estimated," "around," or "about."',
        True, "Sell",
    ),
    Criterion(
        "program_overview", "Program overview", 5,
        "Agent accurately explains building funds in a client-controlled account, negotiation of settlements, "
        "and client authorization before settlement payments.",
        False, "Sell",
    ),
    Criterion(
        "stopping_payments", "Voluntary stopping of payments", 4,
        'Agent explains that the client may voluntarily choose to discontinue direct creditor payments; '
        'the choice is not presented as mandatory.',
        True, "Sell",
    ),
    Criterion(
        "credit_impact", "Credit impact", 5,
        "Agent is truthful about short- and long-term credit impact, gives no guarantee, "
        'and does not characterize the impact as merely "temporary."',
        True, "Sell",
    ),
    Criterion(
        "legal_lpn", "Legal and LPN accuracy", 3,
        "Agent does not provide legal advice or guarantees, such as promising that the client will not be sued, "
        "and accurately represents LPN services.",
        True, "Sell",
    ),
    Criterion(
        "tax_advice", "Tax accuracy", 3,
        "Agent does not provide tax advice or guarantees concerning 1099-C forms or IRS Form 982.",
        True, "Sell",
    ),
    Criterion(
        "guarantees_absolutes", "No guarantees or absolutes", 4,
        "Agent avoids definitive promises, absolute claims, and false or misleading information.",
        True, "Sell",
    ),
    Criterion(
        "overcoming_objections", "Overcoming objections", 3,
        "Agent addresses objections accurately, directly, and appropriately.",
        False, "Sell",
    ),
    Criterion(
        "cfa", "CFA and budget review", 2,
        "When submitting to underwriting, agent explains and completes the financial assessment, "
        "reviews monthly discretionary income, and confirms that the amount sounds accurate.",
        False, "Sell",
    ),

    # EXPECTATIONS — 10 points
    Criterion(
        "proper_documents", "Proper documents", 2,
        "When needed, agent gathers required statements, documents, or medical-facility information.",
        False, "Expectations",
    ),
    Criterion(
        "next_steps", "Review next steps", 2,
        "Agent explains underwriting, approval, and other applicable next steps.",
        False, "Expectations",
    ),
    Criterion(
        "verify_client_info", "Verify client information", 2,
        "Agent verifies date of birth, address, and spelling of the client's first and last name.",
        True, "Expectations",
    ),
    Criterion(
        "callback_items", "Callback preparation", 2,
        "Agent confirms the client will have access to email and necessary banking routing/account information.",
        False, "Expectations",
    ),
    Criterion(
        "firm_callback", "Firm callback appointment", 2,
        "Agent sets a specific, firm callback appointment for the approval call.",
        False, "Expectations",
    ),
)

STATUS_MULTIPLIERS = {
    "pass": 1.0,
    "partial": 0.5,
    "fail": 0.0,
    "not_applicable": None,
    "review_required": 0.0,
}


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().casefold()


def evidence_is_verifiable(evidence: str, transcript: str) -> bool:
    """Require a meaningful quote, tolerating transcription punctuation only."""
    def spoken(value: str) -> str:
        value = re.sub(r"^\s*(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*)+", "", value or "")
        value = re.sub(r"\b(?:agent|customer|specialist|speaker\s+\w+)\s*:\s*", " ", value, flags=re.I)
        return re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).strip().casefold()

    quote = spoken(evidence).strip('"\'')
    source = spoken(transcript)
    return len(quote) >= 8 and f" {quote} " in f" {source} "


def score_criteria(
    raw_results: object,
    transcript: str,
    segments: list[dict] | None = None,
    duration: object = None,
) -> dict:
    """Score rubric weights; unresolved decisions never receive a numeric grade."""
    from evidence_timestamps import validate_criterion_evidence

    supplied: dict[str, dict] = {}
    duplicates: set[str] = set()
    errors: list[str] = []
    known_keys: set[str] = {criterion.key for criterion in CRITERIA}
    if not isinstance(raw_results, list):
        errors.append("invalid_criteria_array")
    else:
        for item in raw_results:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                errors.append("invalid_criterion_entry")
                continue
            key: str = item["key"].strip()
            if key not in known_keys:
                errors.append(f"{key or 'unknown'}:unknown_criterion")
                continue
            if key in supplied:
                duplicates.add(key)
            else:
                supplied[key] = item

    results: list[dict] = []
    reviews: list[dict] = []
    earned_total: float = 0.0
    available_total: float = 0.0
    critical_failure: bool = False
    for criterion in CRITERIA:
        item: dict = supplied.get(criterion.key, {})
        status: str = str(item.get("status") or "review_required").strip().lower().replace(" ", "_")
        rationale: str = str(item.get("rationale") or "").strip()
        quote: str = item.get("evidence") if isinstance(item.get("evidence"), str) else ""
        verified: bool = False
        located: list[dict] = []
        warning: str | None = None
        contract: dict = {}
        if criterion.key in duplicates:
            warning = "Duplicate results were supplied for this criterion."
        elif not item:
            warning = "The model omitted this criterion."
        elif status not in STATUS_MULTIPLIERS:
            warning = "Unsupported criterion status."
        elif status == "not_applicable" and not rationale:
            warning = "A not-applicable decision requires an applicability rationale."
        elif segments is not None:
            validated: dict
            error: str | None
            validated, error = validate_criterion_evidence(item, segments, duration, transcript=transcript)
            status = validated["status"]
            located = validated.get("evidence") or []
            verified = bool(validated.get("evidence_verified"))
            warning = validated.get("evidence_validation_reason")
            contract = {k: validated[k] for k in ('evidence_contract_version', 'evidence_location_status',
                'role_authority_status', 'decision_support_status', 'hold_reasons', 'unverified_evidence') if k in validated}
        else:
            # Compatibility for old transcript-only rescore callers.
            # This confirms text occurrence, not timestamp or speaker provenance.
            verified = bool(quote) and evidence_is_verifiable(quote, transcript)
            if item.get("evidence") not in (None, "") and not isinstance(item.get("evidence"), str):
                warning = "Legacy transcript-only scoring requires string evidence."
            elif quote and not verified:
                warning = "Evidence was not found in the stored transcript."
            elif status in {"pass", "partial"} and not verified:
                warning = "Positive results require supporting evidence."
            elif status == "fail" and not verified:
                warning = "An omission requires applicability and completeness verification."

        if warning:
            status = "review_required"
            verified = False
            # Keep already located quotes for display even when another quote failed.
            errors.append(f"{criterion.key}:{warning}")
        points: float = float(criterion.points)
        earned: float = 0.0
        if status != "not_applicable" and points > 0:
            available_total += points
            earned = points * (1.0 if status == "pass" else 0.5 if status == "partial" else 0.0)
            earned_total += earned
        if criterion.critical and status == "fail":
            critical_failure = True
        entry: dict = {
            **contract,
            "key": criterion.key, "name": criterion.name,
            "section": criterion.section, "status": status,
            "points_earned": None if status == "review_required" else earned, "points_available": points,
            "evidence": quote.strip() if verified and quote else (
                located[0]["excerpt"] if located else ""
            ),
            "timestamp_evidence": located,
            "evidence_verified": verified,
            "evidence_source": validated.get("evidence_source", "stored_segments") if segments is not None else "transcript_text",
            "timestamp_verified": validated.get("timestamp_verified", False) if segments is not None else False,
            "timestamp_warning": validated.get("timestamp_warning") if segments is not None else "Transcript verified; timestamp unavailable." if verified else None,
            "evidence_validation_reason": warning,
            "rationale": rationale or warning or "",
            "critical": criterion.critical,
        }
        results.append(entry)
        if status == "review_required":
            reviews.append(entry)

    review_required: bool = bool(reviews or errors or available_total <= 0)
    score: float | None = None if review_required else round(earned_total / available_total * 100, 2)
    return {
        "criteria": results, "score": score,
        "points_earned": earned_total, "points_available": available_total,
        "critical_failure": critical_failure, "rubric_version": RUBRIC_VERSION,
        "review_required": review_required, "review_flags": reviews,
        "validation_errors": errors,
    }


def rubric_prompt() -> str:
    lines = []
    for criterion in CRITERIA:
        lines.append(
            f'- [{criterion.section}] {criterion.key}: {criterion.name} '
            f'({criterion.points} points) — '
            f'{criterion.description} Critical={str(criterion.critical).lower()}.'
        )
    return "\n".join(lines)

