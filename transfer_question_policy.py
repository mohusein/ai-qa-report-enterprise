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


def resolve(item, segments, duration=None):
    """Keep each prior decision; no customer facts or transcript edits are made."""
    cid = item["criterion_id"]
    key = cid.replace("IDRDEBT_", "DEBT_", 1)
    proof = find_agent_question(cid, segments, duration)
    if proof:
        result = apply_agent_question_credit(item, proof)
        result["question_credit_policy"] = POLICY
        return result
    if key in OUTCOMES:
        # Keep the existing evidence/branch validator's decision and points.
        # A transfer disposition alone never makes calibration criteria optional.
        return item
    path = CONDITIONAL.get(key)
    # A path is established by agent questions, never by a customer response.
    path_questions = {
        "enrolled": {"DEBT_ENROLLED_PROVIDER", "DEBT_COMPARE_INTEREST", "DEBT_ENROLLED_UNSETTLED_AMOUNT"},
        "unenrolled": {"DEBT_CREDIT_CARD_AMOUNT", "DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_PAYMENT_STATUS", "DEBT_INCOME"},
        "behind": {"DEBT_MONTHS_BEHIND"},
    }
    prefix = "IDRDEBT_" if cid.startswith("IDRDEBT_") else "DEBT_"
    active = path and any(find_agent_question(q.replace("DEBT_", prefix, 1), segments, duration)
                          for q in path_questions[path])
    if key in OUTCOMES or path and not active:
        return dict(criterion_id=cid, status="not_applicable", result="NOT_APPLICABLE",
                    points_earned=None, evidence=[], evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale=("Transfer enquiry grading does not require a customer qualification outcome."
                               if key in OUTCOMES else "The agent did not take this conditional script path."))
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
