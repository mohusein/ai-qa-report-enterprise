"""Narrow DEBT rule checks on already validated, independently reviewed turns."""
from __future__ import annotations

import re

from evidence_timestamps import locate_excerpt, normalize_segments
from debt_eligibility_policy import reviewed_minimum_proof


EMAIL_REQUEST = re.compile(
    r"\b(?:would you (?:like|be willing) to (?:provide|share)|"
    r"(?:could|can|may) (?:i (?:have|get)|you (?:provide|share|give))|"
    r"what(?:'s| is))\b[^?]*\b(?:email|e-mail)(?: address)?\b", re.I,
)
NEGATED_REQUEST = re.compile(r"\b(?:did not|didn't|not going to|never|do not|don't)\b", re.I)
ELIGIBILITY_CLAIM = re.compile(r"\byou (?:are eligible|qualify)\b|\byou're eligible\b", re.I)


def _review(item: dict, reason: str, code: str) -> dict:
    return {**item, "status": "review_required", "result": "REVIEW_REQUIRED",
            "rationale": reason, "reason": reason,
            "rule_validation": {"status": "unresolved", "code": code},
            "model_decision": {k: item.get(k) for k in ("status", "rationale", "evidence")}}


def validate_debt_decision(item: dict, previous: list[dict], branch_answers: dict,
                           metadata: dict, duration: object) -> dict:
    """Do not change weights, source roles, evidence gates or eligibility policy."""
    segments = metadata.get("timestamp_segments") or []
    usable = normalize_segments(segments, duration)
    if (metadata.get("transcript_complete") is not True
            or metadata.get("transcript_status") != "completed"
            or len(usable) != len(segments) or not usable
            or any(segments[t["_source_index"]].get("speaker_role_reviewed") is not True for t in usable)
            or item.get("evidence_verified") is not True):
        return item
    criterion_id = item.get("criterion_id")
    if criterion_id == "DEBT_EMAIL":
        requests = [turn for turn in usable if turn["speaker_role"] == "agent"
                    and turn["speaker_id"] and turn["text"].rstrip().endswith("?")
                    and EMAIL_REQUEST.search(turn["text"])
                    and not NEGATED_REQUEST.search(turn["text"])]
        if len(requests) != 1:
            return item
        request = requests[0]
        evidence = locate_excerpt(request["text"], segments, duration)
        if not evidence:
            return item
        enrollment = branch_answers.get("current_enrollment", {}).get("value")
        required = {"DEBT_CURRENT_ENROLLMENT"}
        if enrollment == "no":
            required.update({"DEBT_CREDIT_CARD_AMOUNT", "DEBT_UNSECURED_LOAN_AMOUNT",
                             "DEBT_PAYMENT_STATUS", "DEBT_INCOME"})
            payment = branch_answers.get("payment_status", {}).get("value")
            if payment == "behind":
                required.add("DEBT_MONTHS_BEHIND")
            elif payment != "current":
                return _review(item, "Verify the payment branch before approving the email-request sequence.",
                               "email_branch_unresolved")
        elif enrollment == "yes":
            required.update({"DEBT_ENROLLED_PROVIDER", "DEBT_COMPARE_INTEREST"})
            if branch_answers.get("comparison_interest", {}).get("value") != "yes":
                return _review(item, "Verify the enrolled comparison outcome before approving the email sequence.",
                               "email_branch_unresolved")
            required.add("DEBT_ENROLLED_UNSETTLED_AMOUNT")
        else:
            return _review(item, "Verify current enrollment before approving the email-request sequence.",
                           "email_branch_unresolved")
        source = (request["ingestion_id"], request["recording_id"])
        by_id = {criterion["criterion_id"]: criterion for criterion in previous}
        for key in required:
            criterion = by_id.get(key, {})
            quotes = criterion.get("evidence") or []
            if (criterion.get("status") != "pass" or not quotes
                    or not any(value not in (None, "") for value in source)
                    or any((quote.get("ingestion_id"), quote.get("recording_id")) != source
                           or quote.get("end_seconds", float("inf")) > request["start"] for quote in quotes)):
                return _review(item, "The email request must follow the verified applicable qualification branch.",
                               "email_branch_order_unverified")
        reason = ("The original agent requested an email address after the verified applicable branch. "
                  "The rule requires a request; customer refusal does not require a deduction.")
        return {**item, "status": "pass", "result": "PASS", "evidence": evidence,
                "rationale": reason, "reason": reason,
                "rule_validation": {"status": "verified", "code": "email_request_after_branch"},
                "model_decision": {k: item.get(k) for k in ("status", "rationale", "evidence")}}
    if criterion_id == "DEBT_DISQUALIFICATION_ACCURACY":
        # Preserve a separately established enrolled/no-comparison outcome.
        if (branch_answers.get("current_enrollment", {}).get("value") == "yes"
                and branch_answers.get("comparison_interest", {}).get("value") == "no"):
            return item
        quotes = item.get("evidence") or []
        claim_only = bool(quotes) and all(
            quote.get("speaker_role") == "agent"
            and ELIGIBILITY_CLAIM.search(quote.get("excerpt") or "") for quote in quotes)
        if claim_only:
            proof = reviewed_minimum_proof(previous, branch_answers, metadata, duration)
            if proof is not None:
                reason = (
                    "The reviewed customer credit-card debt meets the owner-approved inclusive $10,000 minimum. "
                    "The prospect is not enrolled, so enrolled comparison refusal does not apply; "
                    "the applicable qualification branch and data accuracy are verified."
                )
                return {**item, "status": "pass", "result": "PASS", "rationale": reason,
                        "reason": reason, "evidence": [proof["evidence"]],
                        "rule_validation": {"status": "verified", "code": "debt_minimum_verified", **proof},
                        "model_decision": {k: item.get(k) for k in ("status", "rationale", "evidence")}}
            return _review(item,
                "The agent's eligibility claim does not establish qualification or a disqualifying answer. "
                "General disinterest is not the enrolled-prospect comparison-refusal rule. "
                "Verify the applicable approved eligibility rule and customer evidence before deciding.",
                "disqualification_rule_not_established")
    return item
