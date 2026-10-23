"""Fixed DEBT/IDRDEBT agent checklist; customer answers never change its denominator."""
from dataclasses import replace

from debt_question_credit import find_agent_question, apply_agent_question_credit, QUESTION_IDS, _agent_turn

POLICY = "fixed-agent-checklist-v2"
QUESTIONS = QUESTION_IDS | {"DEBT_STATE_VERIFIED", "DEBT_EMAIL"}
CONDUCT = {"DEBT_INTRO_IDENTITY", "DEBT_RECORDED_LINE", "DEBT_STATE_PROGRAM_CONTEXT"}
OUTCOMES = {"DEBT_BRANCH_ACCURACY", "DEBT_DATA_ACCURACY", "DEBT_DISQUALIFICATION_ACCURACY"}


def enabled(program, metadata):
    # The ingestion workflow grades transferred calls. Retain the transfer
    # boundary so historical non-transfer rubrics and other programs are stable.
    return program in {"DEBT", "IDRDEBT"} and (
        metadata.get("is_transfer") is True or metadata.get("transfer_completed") is True
        or str(metadata.get("transfer_status") or metadata.get("call_status") or "").upper() == "XFER")


def canonical(cid):
    return cid.replace("IDRDEBT_", "DEBT_", 1)


def profile_for(profile, metadata):
    if not enabled(profile.program, metadata):
        return profile
    criteria = []
    for criterion in profile.criteria:
        key = canonical(criterion.criterion_id)
        if key in QUESTIONS:
            description = criterion.description.replace("verified", "asked").replace("identified", "asked")
            rule = ("Ask the " + description.lower().removesuffix(" asked")
                    + " question. Customer replies are optional for agent credit. "
                    "This is required on every call in the fixed checklist, including formerly conditional follow-ups.")
            criterion = replace(criterion, description=description, rule=rule, conditional=None)
        elif key in OUTCOMES:
            criterion = replace(criterion, points=0, conditional=None,
                                rule="Customer qualification is recorded separately and is not scored in the agent checklist.")
        elif key == "DEBT_SAVINGS_TIMELINE":
            criterion = replace(criterion, points=0)
        criteria.append(criterion)
    return replace(profile, version=profile.program + "-" + POLICY, criteria=tuple(criteria))


def attribution_complete(segments):
    """Unknown customer voices do not hide an already identified agent voice."""
    agents = {}
    for turn in segments:
        if _agent_turn(turn):
            source = (turn.get("ingestion_id"), turn.get("recording_id"))
            agents.setdefault(source, set()).add(turn["speaker_id"])
    if not agents or any(len(voices) != 1 for voices in agents.values()):
        return False
    for turn in segments:
        if not isinstance(turn, dict) or not str(turn.get("text") or "").strip():
            return False
        source = (turn.get("ingestion_id"), turn.get("recording_id"))
        if source not in agents or not turn.get("speaker_id"):
            return False
        if turn["speaker_id"] in agents[source] and not _agent_turn(turn):
            return False
        if turn.get("speaker_role") == "agent" and not _agent_turn(turn):
            return False
    return True


def resolve(item, segments, duration=None, *, metadata=None):
    """Produce agent-only decisions and archive the previous decision."""
    cid = item["criterion_id"]
    key = canonical(cid)
    if key in OUTCOMES or key == "DEBT_SAVINGS_TIMELINE":
        return dict(criterion_id=cid, status="not_applicable", result="NOT_APPLICABLE",
                    points_earned=None, evidence=[], evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale=("Customer qualification is not assessed by the agent checklist."
                               if key in OUTCOMES else "Optional wording carries no checklist points."))
    if key in QUESTIONS:
        proof = find_agent_question(cid, segments, duration)
        if proof:
            result = apply_agent_question_credit(item, proof)
            result["question_credit_policy"] = POLICY
            return result
        quoted_enquiry = bool(item.get("evidence_verified") and item.get("evidence") and all(
            quote.get("speaker_role") == "agent" for quote in item["evidence"]))
        complete = bool(metadata and (
            metadata.get("transcript_complete") is True
            or metadata.get("transcript_status") == "completed" and metadata.get("audio_validation_status") == "valid"
        ) and metadata.get("recording_incomplete") is not True and attribution_complete(segments)
            and not quoted_enquiry)
        return dict(criterion_id=cid, status="fail" if complete else "review_required",
                    result="FAIL" if complete else "REVIEW_REQUIRED",
                    points_earned=0 if complete else None, evidence=[],
                    evidence_type="ABSENCE" if complete else "NONE", evidence_verified=False,
                    question_credit_policy=POLICY, question_credit_previous_decision=item,
                    rationale=("The required question was not asked in the complete attributed agent transcript."
                               if complete else "The source is insufficient to establish whether the required agent question was asked; a located but unsupported enquiry is not treated as an omission."))
    # Conduct statements retain semantic grading, but customer quotes cannot
    # stand in for an agent disclosure or introduction.
    if key in CONDUCT and item.get("status") == "not_applicable":
        return dict(criterion_id=cid, status="review_required", result="REVIEW_REQUIRED",
                    evidence=[], points_earned=None, question_credit_policy=POLICY,
                    question_credit_previous_decision=item,
                    rationale="A required agent statement cannot be excluded from the fixed checklist.")
    if key in CONDUCT and item.get("status") in {"pass", "partial"}:
        quotes = item.get("evidence") or []
        if not quotes or any(quote.get("speaker_role") != "agent" for quote in quotes):
            return dict(criterion_id=cid, status="review_required", result="REVIEW_REQUIRED",
                        evidence=[], points_earned=None, question_credit_policy=POLICY,
                        question_credit_previous_decision=item,
                        rationale="The required agent statement needs source-attributed agent evidence.")
    return item
