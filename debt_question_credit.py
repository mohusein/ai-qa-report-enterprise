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

STATES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|district of columbia|puerto rico|"
    "al|ak|az|ar|ca|co|ct|de|fl|ga|hi|id|il|in|ia|ks|ky|la|me|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|oh|ok|or|pa|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy|dc|pr"
)


def _matches(criterion_id, text):
    # Interrogative predicates must govern this criterion's subject. A generic
    # question elsewhere in a source turn cannot authorize a topic statement.
    income_tail = r"(?:(?: right now| right| correct| currently| at this time| sir| per month| per year| then))*$"
    questions = {
        "DEBT_CURRENT_ENROLLMENT": (
            r"\b(?:are you|have you been) (?:(?:currently|already|still|presently) )?"
            r"(?:enrolled|participating)(?: in| with)? (?:an? |any |the )?debt (?:relief|settlement|management|program)",
            r"\b(?:are you|do you) (?:(?:currently|already|still|presently) )?"
            r"(?:using|taking advantage of|working with) (?:an? |any |the |another )?"
            r"(?:(?:anybody|anyone|a company) (?:on|for) )?debt (?:relief|settlement|management|program)",
        ),
        "DEBT_ENROLLED_PROVIDER": (
            r"\b(?:which|what) debt (?:relief|settlement|management) (?:company|provider) "
            r"(?:are you|do you) (?:currently )?(?:working with|using|enrolled with)",
            r"\bwhat(?:'s| is) (?:the name of )?your debt (?:relief|settlement|management) (?:company|provider)",
            r"\b(?:which|what) company are you (?:currently )?enrolled with",
        ),
        "DEBT_COMPARE_INTEREST": (
            r"\b(?:would you|are you|do you) (?:(?:be|like to|interested in|want to) )*"
            r"compar(?:e|ing) (?:(?:your|the|current|another|different) )*(?:providers?|compan(?:y|ies)|service|savings)",
        ),
        "DEBT_ENROLLED_UNSETTLED_AMOUNT": (
            r"\bhow much (?:of )?(?:(?:your|the|enrolled|debt) )*(?:remains? |is |has )?"
            r"(?:unsettled|left to (?:be )?settle|not (?:been )?settled)",
        ),
        "DEBT_CREDIT_CARD_AMOUNT": (
            r"\bhow much (?:credit card debt do you (?:currently )?(?:have|owe)|do you (?:currently )?(?:owe|have) "
            r"(?:in |on )?(?:your |the )?credit cards?)",
            r"\bhow much credit card debt(?: sir)?$",
            r"\bwhat(?:'s| is) (?:the |your )?(?:total |current )?"
            r"(?:credit card (?:debt|balance)|(?:balance|amount|total) (?:on|of) (?:your |the )?credit cards?)",
        ),
        "DEBT_UNSECURED_LOAN_AMOUNT": (
            r"\b(?:do you have|have you got|are you paying|how much (?:in|do you have in)) "
            r"(?:any |other )?(?:unsecured(?: personal)?|personal|payday|signature) loans?",
            r"^(?:(?:okay|ok|and|so|then) )*any (?:unsecured(?: personal)?|personal|payday|signature) loans?",
            r"\bhow much (?:unsecured|personal|payday|signature) loans? "
            r"(?:do you (?:have|owe)|debt do you have)",
        ),
        "DEBT_PAYMENT_STATUS": (
            r"\bare you (?:currently |still )?(?:making|paying) "
            r"(?:your |the )?(?:minimum|monthly|regular) payments?",
            r"\bare you (?:currently |still |a little )?behind(?: on (?:your |the )?"
            r"(?:credit card |loan )?payments?|(?: right now| sir)?$)",
            r"\bare you (?:currently |still )?(?:current|up to date) "
            r"(?:on|with) (?:your |the )?payments?",
        ),
        "DEBT_MONTHS_BEHIND": (r"\bhow many months (?:behind are you|are you behind)",),
        "DEBT_STATE_VERIFIED": (
            r"\bdo you (?:still |currently )?(?:live|reside) in (?:" + STATES + r")(?: right| correct| sir)?$",
            r"\bare you (?:still |currently )?(?:living in |in )(?:" + STATES + r")(?: right| correct| sir)?$",
            r"\bwhat state do you (?:currently )?(?:live|reside) in",
            r"\b(?:you're|you are) (?:still )?living in (?:" + STATES + r") (?:correct|right)$",
        ),
        "DEBT_EMAIL": (
            r"\bwould you (?:also )?(?:like|be willing) to (?:provide|share|give) (?:an? |your |good )?(?:email|e mail)(?: address)?",
            r"\b(?:can|could|may) (?:i (?:have|get)|you (?:provide|share|give)) (?:me )?(?:an? |your |good )?(?:email|e mail)(?: address)?",
            r"\bwhat(?:'s| is) (?:your |a good )?(?:email|e mail)(?: address)?",
            r"\bwould you like to put one there$",
        ),
        "DEBT_INCOME": (
            r"\bdo you (?:currently )?have (?:an? |any |a source of )?(?:(?:monthly|annual|regular|steady) )?income" + income_tail,
            r"\byou (?:do )?have (?:an? |any |a source of )?income (?:right|correct)$",
            r"\bare you (?:currently )?receiving (?:an? |any )?income" + income_tail,
            r"\bsafe to (?:say|assume)(?: that)? you have (?:an? |any |a source of |some sort of )?income" + income_tail,
            r"\bwhat(?:'s| is) (?:your |the )?(?:monthly |annual |current )?income" + income_tail,
            r"\bhow much income do you (?:have|receive)" + income_tail,
        ),
    }
    for clause in re.split(r"(?<=[?!;.\n])", str(text or "")):
        words = _spoken(clause)
        if re.search(r"\b(?:i (?:did not|didn't|never) ask|you should ask|"
                     r"i (?:asked|would ask|will ask|can ask)|if i ask|don't ask|do not ask)\b", words):
            continue
        if (criterion_id == "DEBT_PAYMENT_STATUS"
                and (clause.rstrip().endswith("?") or re.search(r"\b(?:right|correct)$", words))):
            words = re.sub(r"\b(?:you're|you are)\b", "are you", words)
        if (criterion_id == "DEBT_INCOME" and re.search(r"\bsafe to (?:say|assume)\b", words)
                and not clause.rstrip().endswith("?")):
            continue
        if (criterion_id == "DEBT_EMAIL" and words == "would you like to put one there"
                and not re.search(r"\b(?:email|e mail)\b", _spoken(text))):
            continue
        if (criterion_id == "DEBT_STATE_VERIFIED" and "living in" in words
                and re.search(r"\b(?:you're|you are)\b", words)
                and not clause.rstrip().endswith("?")):
            continue
        if any(re.search(pattern + r"\b", words) for pattern in questions.get(criterion_id, ())):
            return True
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


def question_exclusions(branch_answers):
    """Return exclusions from already validated answers, never question credit."""
    enrollment = branch_answers.get("current_enrollment", {}).get("value", "unknown")
    comparison = branch_answers.get("comparison_interest", {}).get("value", "unknown")
    payment = branch_answers.get("payment_status", {}).get("value", "unknown")
    return {
        "DEBT_ENROLLED_PROVIDER": enrollment == "no",
        "DEBT_COMPARE_INTEREST": enrollment == "no",
        "DEBT_ENROLLED_UNSETTLED_AMOUNT": enrollment == "no" or enrollment == "yes" and comparison == "no",
        "DEBT_CREDIT_CARD_AMOUNT": enrollment == "yes",
        "DEBT_UNSECURED_LOAN_AMOUNT": enrollment == "yes",
        "DEBT_PAYMENT_STATUS": enrollment == "yes",
        "DEBT_INCOME": enrollment == "yes",
        "DEBT_MONTHS_BEHIND": payment == "current",
    }


def _card_context_continues(turns, question):
    for turn in turns:
        if not isinstance(turn, dict):
            return False
        if any(turn.get(key) != question.get(key) for key in ("ingestion_id", "recording_id")):
            return False
        words = _spoken(turn.get("text", ""))
        # A new debt subject makes "those" ambiguous, even if the original
        # credit-card question and follow-up are both from the same agent.
        if re.search(r"\b(?:loans?|mortgages?|medical|tax|student|auto)\b", words):
            return False
        if re.search(r"\b(?:no|don't have|do not have|without)\b.*\bcredit cards?\b", words):
            return False
    return True


def find_agent_question(criterion_id, segments, duration=None):
    original_id = criterion_id
    criterion_id = criterion_id.replace("IDRDEBT_", "DEBT_", 1)
    if criterion_id not in QUESTION_IDS | {"DEBT_STATE_VERIFIED", "DEBT_EMAIL"}:
        return None
    for index, turn in enumerate(segments):
        if not _agent_turn(turn):
            continue
        entries = [{"segment_index": index, "excerpt": turn.get("text", "")}]
        matched = _matches(criterion_id, turn.get("text", ""))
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
                        and _card_context_continues(segments[previous_index + 1:index], turn)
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
