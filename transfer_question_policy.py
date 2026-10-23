"""Owner-approved transfer enquiry scoring, independent of customer replies."""
from debt_question_credit import find_agent_question, apply_agent_question_credit, QUESTION_IDS

POLICY = "transfer-agent-questions-v2-outcome-credit"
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


def _outcome_credit(item, segments, duration):
    """Score the applicable enquiries, without asserting customer facts."""
    prefix = "IDRDEBT_" if item["criterion_id"].startswith("IDRDEBT_") else "DEBT_"
    proofs = {key: find_agent_question(key.replace("DEBT_", prefix, 1), segments, duration)
              for key in sorted(QUESTIONS)}
    active_paths = {path for key, path in CONDITIONAL.items() if proofs[key]}
    # A transfer alone cannot establish that qualification questions were asked.
    if not active_paths.intersection({"enrolled", "unenrolled"}):
        active_paths.add("unenrolled")
    required = {key for key in QUESTIONS
                if key not in CONDITIONAL or CONDITIONAL[key] in active_paths}
    missing = sorted(key for key in required if not proofs[key])
    if missing:
        decision = dict(criterion_id=item["criterion_id"], status="fail", result="FAIL",
                        evidence=[], evidence_verified=False, timestamp_verified=False,
                        evidence_type="NONE",
                        rationale="Required agent questions were not verified: " +
                        ", ".join(key.replace("DEBT_", prefix, 1) for key in missing) + ".")
    else:
        evidence = []
        for key in sorted(required):
            for entry in proofs[key]["evidence"]:
                if entry not in evidence:
                    evidence.append(entry)
        decision = dict(criterion_id=item["criterion_id"], status="pass", result="PASS",
                        evidence=evidence, evidence_verified=True,
                        timestamp_verified=all(proofs[key].get("timestamp_verified") for key in required),
                        evidence_type=proofs[sorted(required)[0]]["evidence_type"],
                        rationale="The agent asked the applicable qualification questions. "
                        "Full enquiry credit is awarded; customer replies and a customer "
                        "qualification outcome are not required.")
    result = apply_agent_question_credit(item, decision)
    result["question_credit_policy"] = POLICY
    return result


def enabled(program, metadata):
    return program in {"DEBT", "IDRDEBT"} and (
        metadata.get("is_transfer") is True or metadata.get("transfer_completed") is True
        or str(metadata.get("transfer_status") or metadata.get("call_status") or "").upper() == "XFER")


def resolve(item, segments, duration=None):
    """Keep each prior decision; no customer facts or transcript edits are made."""
    cid = item["criterion_id"]
    key = cid.replace("IDRDEBT_", "DEBT_", 1)
    if key in OUTCOMES:
        return _outcome_credit(item, segments, duration)
    proof = find_agent_question(cid, segments, duration)
    if proof:
        result = apply_agent_question_credit(item, proof)
        result["question_credit_policy"] = POLICY
        return result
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
    if path and not active:
        return dict(criterion_id=cid, status="not_applicable", result="NOT_APPLICABLE",
                    points_earned=None, evidence=[], evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale="The agent did not take this conditional script path.")
    if key in QUESTIONS:
        return dict(criterion_id=cid, status="fail", result="FAIL",
                    points_earned=0, evidence=[], evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale="The required agent question was not verified in the source transcript.")
    return item
