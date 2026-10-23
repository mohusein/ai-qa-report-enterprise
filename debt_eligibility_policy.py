"""Owner-approved DEBT amount rule; conservative proof for reviewed QA calls."""
from decimal import Decimal
import re

from evidence_timestamps import _amount_tokens, locate_reviewed_amount, normalize_segments
from evidence_contract import credit_authorized

MINIMUM_QUALIFYING_DEBT = Decimal("10000")
POLICY_VERSION = "debt-minimum-owner-2026-10-22-v1"
POLICY_SOURCE = "docs/DEBT_ELIGIBILITY_POLICY.md"

# A payment/income number mentioned alongside debt is not a debt balance.
CREDIT_AMOUNT_QUESTION = re.compile(
    r"\bhow much (?:credit[ -]?card debt|(?:do you|you) (?:currently )?owe "
    r"(?:in|on) (?:your )?credit[ -]?cards?)\b", re.I,
)


def reviewed_minimum_proof(previous: list[dict], branch_answers: dict,
                           metadata: dict, duration: object) -> dict | None:
    """Prove one qualifying credit-card balance; never add echoes or select a maximum.

    Other types, aggregation, uncertain amounts and conflicting corrections
    remain unresolved here. They are not automatically deemed ineligible.
    """
    if branch_answers.get("current_enrollment", {}).get("value") != "no":
        return None
    required = {"DEBT_CURRENT_ENROLLMENT", "DEBT_CREDIT_CARD_AMOUNT",
                "DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_PAYMENT_STATUS", "DEBT_INCOME",
                "DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY"}
    payment = branch_answers.get("payment_status", {}).get("value")
    if payment == "behind":
        required.add("DEBT_MONTHS_BEHIND")
    elif payment != "current":
        return None
    by_id = {item["criterion_id"]: item for item in previous}
    if any(by_id.get(key, {}).get("status") != "pass"
           or by_id[key].get("evidence_verified") is not True or not credit_authorized(by_id[key]) for key in required):
        return None
    segments = metadata.get("timestamp_segments") or []
    if any(s.get('grading_authorized') is False
           or (s.get('contextual_role') or {}).get('grading_authorized') is False for s in segments):
        return None
    usable = normalize_segments(segments, duration)
    if (not usable or len(usable) != len(segments)
            or metadata.get("transcript_complete") is not True
            or metadata.get("transcript_status") != "completed"
            or any(segment.get("speaker_role_reviewed") is not True for segment in segments)):
        return None
    if any(turn["speaker_role"] not in {"agent", "homeowner", "customer", "banker"}
           or not turn["speaker_id"]
           or str(turn["speaker_id"]).strip().casefold() in {"unknown", "none", "null", "unresolved"}
           for turn in usable):
        return None
    balances = []
    for turn in usable:
        if turn["speaker_role"] not in {"homeowner", "customer"}:
            continue
        located = locate_reviewed_amount(
            {"excerpt": turn["text"], "amount_turn_index": turn["_source_index"]}, segments, duration,
        )
        if not located:
            continue
        evidence = located[0]
        context = evidence["amount_context"]
        if (len(context) != 1 or not CREDIT_AMOUNT_QUESTION.search(context[0]["excerpt"])
                or re.search(r"\b(?:payment|payments|income|salary|interest|rate)\b", context[0]["excerpt"], re.I)):
            continue
        amounts = _amount_tokens(evidence["excerpt"])
        if len(amounts) == 1:
            balances.append((Decimal(amounts[0]), evidence))
    if not balances or len({value for value, _ in balances}) != 1:
        return None
    value, evidence = balances[0]
    if value < MINIMUM_QUALIFYING_DEBT:
        return None
    located_turns = {quote["amount_turn_index"] for _, quote in balances}
    for turn in usable:
        if (turn["speaker_role"] in {"homeowner", "customer"}
                and turn["_source_index"] not in located_turns
                and re.search(r"\d|\b(?:thousand|hundred|dollars?|bucks?)\b|"
                              r"\b(?:actually|correction|rather|instead)\b.*\b(?:one|two|three|four|five|six|seven|eight|nine|ten|debt|owe|balance)\b",
                              turn["text"], re.I)):
            # Do not choose the largest amount, ignore a later correction, or
            # automatically aggregate multiple balances/debt types.
            return None
    source = (evidence["ingestion_id"], evidence["recording_id"])
    for key in required:
        quotes = by_id[key].get("evidence") or []
        if not quotes or any((quote.get("ingestion_id"), quote.get("recording_id")) != source for quote in quotes):
            return None
    # The amount must also be the evidence actually used by the credit criterion.
    credit_evidence = by_id["DEBT_CREDIT_CARD_AMOUNT"].get("evidence") or []
    if not any(quote.get("speaker_role") in {"homeowner", "customer"}
               and quote.get("start_seconds") == evidence["start_seconds"]
               and quote.get("end_seconds") == evidence["end_seconds"]
               and _amount_tokens(quote.get("excerpt")) == (str(value),)
               for quote in credit_evidence):
        return None
    return {"policy_version": POLICY_VERSION, "policy_source": POLICY_SOURCE,
            "minimum_inclusive": str(MINIMUM_QUALIFYING_DEBT), "maximum": None,
            "verified_customer_debt": str(value), "evidence": evidence,
            "enrollment_branch": "not_enrolled", "comparison_refusal_branch": "not_applicable"}
