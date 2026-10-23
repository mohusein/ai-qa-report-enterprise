"""Narrow DEBT rule checks on already validated, independently reviewed turns."""
from __future__ import annotations

import re

from evidence_timestamps import locate_excerpt, normalize_segments, locate_reviewed_reply, _spoken
from debt_eligibility_policy import reviewed_minimum_proof
from evidence_contract import credit_authorized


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



def _reviewed_no_loans_enquiry(criterion: dict, segments: list[dict], duration: object) -> list[dict]:
    """Locate the reviewed no-other-loans fact without assigning a grade.

    A reviewed, explicit no-other-loans reply completes this enquiry even when
    the separate unsecured-debt criterion failed its collateral-exclusion rule.
    Unknown answers, missing questions and positive/qualified replies stay pending.
    """
    if (criterion.get("criterion_id") != "DEBT_UNSECURED_LOAN_AMOUNT"
            or criterion.get("evidence_verified") is not True):
        return []
    question_pattern = re.compile(
        r"(?:and then )?do you have any (?:unsecured personal loans?|"
        r"personal loans?(?: or payday loans?)?|payday loans?)(?: anything like that)?"
    )
    negative_pattern = re.compile(r"(?:no|nope|none|no i don't(?: have any)?|i don't have any)")
    usable = {turn["_source_index"]: turn for turn in normalize_segments(segments, duration)}
    matches = []
    for index, question in usable.items():
        if not question_pattern.fullmatch(_spoken(question["text"])):
            continue
        # The failed criterion must itself cite this complete question.
        if not any(_spoken(quote.get("excerpt")) == _spoken(question["text"])
                   and quote.get("start_seconds") == question["start"]
                   and quote.get("end_seconds") == question["end"]
                   and (quote.get("ingestion_id"), quote.get("recording_id")) ==
                       (question["ingestion_id"], question["recording_id"])
                   for quote in criterion.get("evidence") or []):
            continue
        reply = usable.get(index + 1)
        if reply is None or not negative_pattern.fullmatch(_spoken(reply["text"])):
            continue
        located = locate_reviewed_reply({"turn_index": index + 1,
            "question_turn_index": index, "question_excerpt": question["text"],
            "excerpt": reply["text"]}, segments, duration)
        if located:
            matches.extend(located)
    return matches if len(matches) == 1 else []


def _completed_failed_loan_enquiry(criterion: dict, segments: list[dict], duration: object) -> list[dict]:
    if criterion.get("status") != "fail":
        return []
    return _reviewed_no_loans_enquiry(criterion, segments, duration)


def _reviewed_current_payments(item: dict, branch_answers: dict,
                               segments: list[dict], duration: object) -> list[dict]:
    if branch_answers.get("payment_status", {}).get("value") != "current":
        return []
    usable = {t["_source_index"]: t for t in normalize_segments(segments, duration)}
    answers = re.compile(r"(?:more than (?:the )?minimum|(?:the )?minimum(?: payments)?|"
                         r"i(?:'m| am) (?:making|paying) (?:more than (?:the )?)?minimum(?: payments)?)")
    matches = []
    for index, question in usable.items():
        words = _spoken(question["text"])
        if not re.search(r"\b(?:are you|do you) (?:making|paying)\b.*\bminimum\b", words):
            continue
        if not any(_spoken(q.get("excerpt")) == words
                   and q.get("start_seconds") == question["start"]
                   and q.get("end_seconds") == question["end"]
                   and (q.get("ingestion_id"), q.get("recording_id")) ==
                       (question["ingestion_id"], question["recording_id"])
                   for q in item.get("evidence") or []):
            continue
        reply = usable.get(index + 1)
        if reply is None or not answers.fullmatch(_spoken(reply["text"])):
            continue
        matched = locate_reviewed_reply({"turn_index": index + 1,
            "question_turn_index": index, "question_excerpt": question["text"],
            "excerpt": reply["text"]}, segments, duration)
        if matched:
            matches.extend(matched)
    return matches if len(matches) == 1 else []


def _semantic_pass(item: dict, evidence: list[dict], code: str, reason: str) -> dict:
    return {**item, "status": "pass", "result": "PASS", "evidence": evidence,
            "evidence_verified": True, "evidence_type": "PRESENT",
            "reason": reason, "rationale": reason,
            "rule_validation": {"status": "verified", "code": code,
                                "policy": "debt-flexible-script-v6"},
            "model_decision": {k: item.get(k) for k in ("status", "rationale", "evidence")}}

def validate_debt_decision(item: dict, previous: list[dict], branch_answers: dict,
                           metadata: dict, duration: object) -> dict:
    """Do not change weights, source roles, evidence gates or eligibility policy."""
    segments = metadata.get("timestamp_segments") or []
    if item.get('criterion_id') == 'DEBT_CURRENT_ENROLLMENT':
        from debt_branch_evidence import enrollment_question
        from evidence_timestamps import validate_criterion_evidence
        # Question credit does not require a customer answer or authorize a branch.
        for index, turn in enumerate(segments):
            if turn.get('speaker_role') != 'agent' or not enrollment_question(turn.get('text')):
                continue
            proof, error = validate_criterion_evidence({'status': 'pass', 'evidence': [
                {'segment_index': index, 'excerpt': turn['text']}]}, segments, duration)
            if error or not credit_authorized(proof):
                continue
            result = _semantic_pass(item, proof['evidence'], 'enrollment_question_asked',
                'The agent asked about current debt-relief enrollment. The customer enrollment answer and conditional path are evaluated separately.')
            result['model_decision']['evidence_validation'] = {key: item[key] for key in (
                'original_evidence', 'unverified_evidence', 'evidence_validation_code',
                'evidence_validation_reason', 'evidence_validation_details') if key in item}
            for key in ('evidence_contract_version', 'evidence_location_status', 'role_authority_status',
                        'decision_support_status', 'evidence_source', 'timestamp_verified', 'timestamp_warning'):
                if key in proof:
                    result[key] = proof[key]
                else:
                    result.pop(key, None)
            for key in ('evidence_validation_code', 'evidence_validation_reason', 'evidence_validation_details',
                        'unverified_evidence', 'original_evidence'):
                result.pop(key, None)
            result['hold_reasons'] = [h for h in item.get('hold_reasons', [])
                if h.get('code') not in {'role_uncertainty', 'model_uncertainty', 'quote_location_mismatch'}]
            return result
        return item
    if any(s.get('grading_authorized') is False
           or (s.get('contextual_role') or {}).get('grading_authorized') is False for s in segments):
        return item
    if item.get('evidence_contract_version') == 2 and (
            item.get('role_authority_status') != 'established'
            or any(q.get('location_only') for q in item.get('evidence') or [])):
        return item
    usable = normalize_segments(segments, duration)
    if (metadata.get("transcript_complete") is not True
            or metadata.get("transcript_status") != "completed"
            or len(usable) != len(segments) or not usable
            or any(segments[t["_source_index"]].get("speaker_role_reviewed") is not True for t in usable)
            or item.get("evidence_verified") is not True):
        return item
    criterion_id = item.get("criterion_id")
    if (branch_answers.get("current_enrollment", {}).get("value") == "no"
            and item.get("status") in {"pass", "partial", "fail", "review_required"}):
        if criterion_id == "DEBT_UNSECURED_LOAN_AMOUNT":
            proof = _reviewed_no_loans_enquiry(item, segments, duration)
            if proof:
                return _semantic_pass(item, proof, "reviewed_no_other_loans",
                    "The reviewed customer explicitly reported no personal or payday loans. "
                    "The enquiry is satisfied; irrelevant collateral-exclusion wording is not required. "
                    "Collateral-backed balances remain excluded from qualifying debt.")
        if criterion_id == "DEBT_PAYMENT_STATUS":
            proof = _reviewed_current_payments(item, branch_answers, segments, duration)
            if proof:
                return _semantic_pass(item, proof, "reviewed_current_payment_answer",
                    "The reviewed customer confirmed minimum or more-than-minimum payments. "
                    "This establishes the current-payment branch without an additional behind alternative.")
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
        completion_evidence = []
        for key in required:
            criterion = by_id.get(key, {})
            quotes = criterion.get("evidence") or []
            completed_failure = _completed_failed_loan_enquiry(criterion, segments, duration)
            if ((criterion.get("status") != "pass" and not completed_failure)
                    or criterion.get("evidence_verified") is not True or not quotes
                    or not any(value not in (None, "") for value in source)
                    or any((quote.get("ingestion_id"), quote.get("recording_id")) != source
                           or quote.get("end_seconds", float("inf")) > request["start"] for quote in quotes)):
                return _review(item, "The email request must follow the verified applicable qualification branch.",
                               "email_branch_order_unverified")
            if completed_failure:
                # Include the answer in the ordering/source checks as well as the question.
                if any((quote.get("ingestion_id"), quote.get("recording_id")) != source
                       or quote["end_seconds"] > request["start"] for quote in completed_failure):
                    return _review(item, "The email request must follow the completed loan enquiry.",
                                   "email_branch_order_unverified")
                completion_evidence.append({"criterion_id": key, "criterion_status": "fail",
                    "basis": "reviewed_no_other_loans_answer", "evidence": completed_failure})
        reason = ("The original agent requested an email address after the verified applicable branch. "
                  "The rule requires a request; customer refusal does not require a deduction.")
        return {**item, "status": "pass", "result": "PASS", "evidence": evidence,
                "rationale": reason, "reason": reason,
                "rule_validation": {"status": "verified", "code": "email_request_after_branch",
                                    "completion_evidence": completion_evidence},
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
