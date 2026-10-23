"""Owner-approved transfer enquiry scoring, independent of customer replies."""
from debt_question_credit import find_agent_question, apply_agent_question_credit, QUESTION_IDS

POLICY = "transfer-agent-questions-v1"
QUESTIONS = QUESTION_IDS | {"DEBT_STATE_VERIFIED", "DEBT_EMAIL"}
CONDITIONAL = {
    "DEBT_ENROLLED_PROVIDER": "enrolled",
    "DEBT_COMPARE_INTEREST": "enrolled",
    "DEBT_ENROLLED_UNSETTLED_AMOUNT": "enrolled",
    "DEBT_CREDIT_CARD_AMOUNT": "unenrolled",
    "DEBT_UNSECURED_LOAN_AMOUNT": "unenrolled",
    "DEBT_PAYMENT_STATUS": "unenrolled",
    "DEBT_INCOME": "unenrolled",
    "DEBT_MONTHS_BEHIND": "behind",
}
OUTCOMES = {"DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY", "DEBT_DISQUALIFICATION_ACCURACY"}


def enabled(program, metadata):
    return program in {"DEBT", "IDRDEBT"} and (
        metadata.get("is_transfer") is True or metadata.get("transfer_completed") is True
        or str(metadata.get("transfer_status") or metadata.get("call_status") or "").upper() == "XFER")


def resolve(item, segments, duration=None, *, branch_answers=None):
    """Keep each prior decision; no customer facts or transcript edits are made."""
    cid = item["criterion_id"]
    key = cid.replace("IDRDEBT_", "DEBT_", 1)
    proof = find_agent_question(cid, segments, duration)
    if proof:
        result = apply_agent_question_credit(item, proof)
        result["question_credit_policy"] = POLICY
        return result
    path = CONDITIONAL.get(key)
    # Only already validated customer evidence may authorize an exclusion.
    # Missing questions are omissions, not proof that a path was inapplicable.
    answers = branch_answers or {}
    def value(field):
        answer = answers.get(field) or {}
        return answer.get("value") if answer.get("validation_status") == "verified" else "unknown"
    enrollment, comparison, payment = (value(f) for f in
        ("current_enrollment", "comparison_interest", "payment_status"))
    excluded = (
        path == "enrolled" and enrollment == "no"
        or path == "unenrolled" and enrollment == "yes"
        or key == "DEBT_ENROLLED_UNSETTLED_AMOUNT" and enrollment == "yes" and comparison == "no"
        or path == "behind" and payment == "current"
    )
    if key in OUTCOMES or excluded:
        return dict(criterion_id=cid, status="not_applicable", result="NOT_APPLICABLE",
                    points_earned=None, evidence=[], evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    applicability_proof=answers if excluded else {},
                    rationale=("Transfer enquiry grading does not require a customer qualification outcome."
                               if key in OUTCOMES else
                               "Verified customer branch evidence makes this requirement inapplicable."))
    if path:
        known = (enrollment in {"yes", "no"} if path != "behind" else payment == "behind")
        if key == "DEBT_ENROLLED_UNSETTLED_AMOUNT" and enrollment == "yes":
            known = comparison == "yes"
        if not known:
            return dict(criterion_id=cid, status="review_required", result="REVIEW_REQUIRED",
                        points_earned=None, evidence=[], evidence_verified=False,
                        question_credit_policy=POLICY, question_credit_previous_decision=item,
                        rationale="Conditional applicability is unresolved; missing questions cannot authorize exclusion.")
    if key in QUESTIONS:
        complete_roles = bool(segments) and all(
            isinstance(turn, dict) and turn.get("speaker_role") in
            {"agent", "customer", "homeowner", "specialist", "system"}
            for turn in segments)
        return dict(criterion_id=cid, status="fail" if complete_roles else "review_required",
                    result="FAIL" if complete_roles else "REVIEW_REQUIRED",
                    points_earned=0 if complete_roles else None, evidence=[],
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale=("The required agent question was not found in the complete attributed transcript."
                               if complete_roles else "Agent question evidence cannot be located reliably in the source speaker attribution."))
    return item
