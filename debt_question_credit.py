"""Credit a verified original-agent enquiry independently of customer answers.

This policy measures asking the question. It never establishes a branch value,
customer amount, income, eligibility, or an exclusion from the scoring rubric.
"""
from __future__ import annotations

import re

from evidence_timestamps import _spoken, validate_criteria


POLICY = "debt-agent-question-credit-v1"
QUESTION_IDS = frozenset({
    "DEBT_CURRENT_ENROLLMENT", "DEBT_ENROLLED_PROVIDER", "DEBT_COMPARE_INTEREST",
    "DEBT_ENROLLED_UNSETTLED_AMOUNT", "DEBT_CREDIT_CARD_AMOUNT",
    "DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_PAYMENT_STATUS", "DEBT_MONTHS_BEHIND",
    "DEBT_INCOME",
})


def _matches(criterion_id, text):
    words = _spoken(text)
    # Statements, hypothetical coaching, and a claim of having asked do not
    # establish a question addressed to this prospect.
    if re.search(r"\b(?:i (?:did not|didn't|never) ask|you should ask|"
                 r"i (?:asked|would ask|will ask|can ask)|if i ask|don't ask|do not ask)\b", words):
        return False
    # Confirming an explicit credit-card amount is an amount enquiry, not
    # proof that the amount is true. Other financial metrics cannot use it.
    amount_confirmation = bool(criterion_id == "DEBT_CREDIT_CARD_AMOUNT"
        and text.rstrip().endswith("?")
        and re.search(r"^(?:(?:alrighty|alright|okay|ok|and|so|ma'am|sir) )*you said [0-9]+(?:[,.][0-9]+)*(?:k| thousand)?\b", words)
        and re.search(r"\b(?:correct|right)\b", words)
        and not re.search(r"\b(?:limits?|rewards?|salary|income|credit score)\b", words))
    enquiry = bool(re.search(
        r"\b(?:are you|do you|have you|did you|would you|can you|could you|"
        r"how (?:much|many)|which|what(?:'s| is| company| provider)|"
        r"you (?:do )?have .+ (?:right|correct)|safe to (?:say|assume)(?: that)? you have)\b", words,
    ))
    enquiry = enquiry or bool(re.match(
        r"^(?:(?:okay|ok|and|so|then) )*any (?:unsecured|personal|payday|signature) loans?\b", words,
    ))
    if text.rstrip().endswith("?"):
        prefix = r"^(?:(?:okay|ok|and|so|then) )*"
        if criterion_id == "DEBT_CURRENT_ENROLLMENT":
            enquiry = enquiry or bool(re.search(prefix + r"(?:you're|you are) (?:currently )?(?:working with|using|enrolled in)\b", words))
        elif criterion_id == "DEBT_UNSECURED_LOAN_AMOUNT":
            enquiry = enquiry or bool(re.search(prefix + r"you (?:got|have) any (?:personal|payday|signature|unsecured) loans?\b", words))
        elif criterion_id == "DEBT_PAYMENT_STATUS":
            enquiry = enquiry or bool(re.search(prefix + r"you (?:currently |still )?(?:making|paying)\b", words))
    enquiry = enquiry or amount_confirmation
    if not enquiry:
        return False
    if criterion_id == "DEBT_CURRENT_ENROLLMENT":
        return bool(re.search(r"\b(?:enrolled|using|taking advantage|working with)\b", words)
                    and re.search(r"\bdebt (?:relief|settlement|management|programs?)\b", words))
    if criterion_id == "DEBT_ENROLLED_PROVIDER":
        return bool(re.search(r"\b(?:which|what)\b.*\b(?:company|provider)\b", words)
                    and re.search(r"\b(?:debt|enrolled|working with|using)\b", words))
    if criterion_id == "DEBT_COMPARE_INTEREST":
        return bool(re.search(r"\bcompar(?:e|ing)\b", words)
                    and re.search(r"\b(?:provider|company|companies|service|savings)\b", words))
    if criterion_id == "DEBT_ENROLLED_UNSETTLED_AMOUNT":
        return bool(re.search(r"\bhow much\b", words)
                    and re.search(r"\b(?:unsettled|remains? to be settled|not (?:been )?settled)\b", words))
    if criterion_id == "DEBT_CREDIT_CARD_AMOUNT":
        return bool((re.search(r"\bhow much\b|\bwhat(?:'s| is)\b.*\b(?:balance|amount|total)\b", words) or amount_confirmation)
                    and re.search(r"\bcredit cards?\b", words))
    if criterion_id == "DEBT_UNSECURED_LOAN_AMOUNT":
        return bool(re.search(r"\b(?:unsecured|personal|payday|signature) loans?\b", words))
    if criterion_id == "DEBT_PAYMENT_STATUS":
        return bool(re.search(r"\b(?:minimum|current|up to date|behind)\b", words)
                    and re.search(r"\b(?:payments?|paying|making|are you behind)\b", words))
    if criterion_id == "DEBT_MONTHS_BEHIND":
        return bool(re.search(r"\bhow many months\b", words) and "behind" in words)
    if criterion_id == "DEBT_INCOME":
        return bool(re.search(r"\bincome\b", words)
                    and re.search(r"\b(?:have|receiving|receive|how much)\b|\bwhat(?:'s| is)\b", words))
    return False


def _agent_turn(turn):
    if not isinstance(turn, dict) or turn.get("speaker_role") != "agent" or not turn.get("speaker_id"):
        return False
    if not any(turn.get(key) not in (None, "") for key in ("ingestion_id", "recording_id")):
        return False
    if turn.get("speaker_role_reviewed") is False:
        return False
    # Contextual-role hypotheses never establish or override the stored role.
    # An explicit denial on the source turn itself still blocks credit.
    return turn.get("grading_authorized") is not False


def find_agent_question(criterion_id, segments, duration=None):
    original_id = criterion_id
    criterion_id = criterion_id.replace("IDRDEBT_", "DEBT_", 1)
    extra = criterion_id in {"DEBT_STATE_VERIFIED", "DEBT_EMAIL"}
    if criterion_id not in QUESTION_IDS and not extra:
        return None
    for index, turn in enumerate(segments):
        if not _agent_turn(turn):
            continue
        entries = [{"segment_index": index, "excerpt": turn.get("text", "")}]
        matched = _matches(criterion_id, turn.get("text", ""))
        if extra:
            words = _spoken(turn.get("text", ""))
            enquiry = (re.search(r"\b(?:do you|are you|what|which|can you|could you|would you)\b", words)
                       or re.search(r"\byou(?:'re| are) living\b.+\b(?:correct|right)\b", words))
            matched = bool(enquiry
                           and re.search(r"\b(?:email|e mail)\b" if criterion_id.endswith("EMAIL")
                                         else r"\b(?:live|living|reside|state|are you still in)\b", words)
                           and not re.search(r"\b(?:should ask|i asked|would ask|never ask)\b", words))
        # "How much do you owe on those?" requires an actual, nearby agent
        # credit-card question on the same source and voice, not a customer amount.
        if (not matched and criterion_id == "DEBT_CREDIT_CARD_AMOUNT"
                and re.search(r"\bhow much do you owe on (?:those|them)\b", _spoken(turn.get("text", "")))):
            for previous_index in range(index - 1, max(-1, index - 4), -1):
                previous = segments[previous_index]
                if not isinstance(previous, dict) or previous.get("speaker_role") != "agent":
                    continue
                same_source = all(previous.get(k) == turn.get(k)
                                  for k in ("speaker_id", "ingestion_id", "recording_id"))
                try:
                    gap = float(turn.get("start", turn.get("start_seconds"))) - float(
                        previous.get("end", previous.get("end_seconds")))
                except (TypeError, ValueError):
                    gap = None
                if (_agent_turn(previous) and same_source
                        and (gap is None or 0 <= gap <= 30)
                        and re.search(r"\bdo you have any credit card debt\b", _spoken(previous.get("text", "")))):
                    entries.insert(0, {"segment_index": previous_index, "excerpt": previous["text"]})
                    matched = True
                break
        if not matched:
            continue
        validated, errors = validate_criteria([
            {"criterion_id": original_id, "status": "pass", "evidence": entries,
             "rationale": "The agent asked the required question; a customer reply is not required for enquiry credit."},
        ], segments, duration)
        if not errors and validated and validated[0].get("evidence_verified"):
            return validated[0]
    return None


def apply_agent_question_credit(item, proof):
    """Archive the previous decision while clearing resolved active warnings."""
    if proof is None:
        return item
    original = dict(item)
    result = {**item, **proof, "points_earned": None,
              "question_credit_policy": POLICY,
              "question_credit_previous_decision": original}
    for key in ("branch_blockers", "unverified_evidence", "evidence_validation_code",
                "evidence_validation_reason", "evidence_validation_details",
                "evidence_validation_warning", "rule_validation"):
        result.pop(key, None)
    return result
