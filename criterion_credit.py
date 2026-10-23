"""Point-preserving question labels, applied after evidence and branch validation."""
import math
from evidence_contract import credit_authorized, hold
import re


def _complete_income_confirmation(item):
    """A located affirmative reply completes the income-verification requirement."""
    if (item.get("criterion_id") != "DEBT_INCOME"
            or item.get("status") not in {"pass", "partial"}
            or item.get("evidence_verified") is not True
            or item.get("branch_blockers")
            or item.get("semantic_validation", {}).get("supported") is False
            or item.get("rule_validation", {}).get("status") == "unresolved"):
        return False
    from evidence_timestamps import _spoken
    for reply in item.get("evidence") or []:
        question = reply.get("question_context") or {}
        if (reply.get("evidence_match_method") not in {"source_question_reply", "reviewed_question_reply"}
                or reply.get("speaker_role") not in {"customer", "homeowner"}
                or question.get("speaker_role") != "agent"
                or not reply.get("speaker_id") or not question.get("speaker_id")
                or reply["speaker_id"] == question["speaker_id"]
                or (reply.get("ingestion_id"), reply.get("recording_id")) !=
                   (question.get("ingestion_id"), question.get("recording_id"))
                or not any(reply.get(k) not in (None, "") for k in ("ingestion_id", "recording_id"))):
            continue
        if (re.fullmatch(r"(?:(?:okay|ok|and|so) )*(?:you do have an income correct|"
                         r"do you (?:currently )?have (?:an? |any |a source of )?income(?: right now)?|"
                         r"are you (?:currently )?receiving (?:an? |any )?income)",
                         _spoken(question.get("excerpt")))
                and _spoken(reply.get("excerpt")) in
                {"yes", "yeah", "yep", "yup", "yes i do", "i do", "yes i have an income"}):
            return True
    return False


def question_credit(item):
    status = str(item.get("status") or "").lower()
    weight = item.get("points", item.get("points_available"))
    if status not in {"pass", "partial", "fail"}:
        return status, None
    if item.get('scoring_conflict'):
        return 'review_required', None
    if not credit_authorized(item):
        return "review_required", None
    if not isinstance(weight, (int, float)) or isinstance(weight, bool) or not math.isfinite(weight) or weight < 0:
        return "review_required", None
    earned = item.get("points_earned")
    if earned is None:
        earned = weight * {"pass": 1, "partial": .5, "fail": 0}[status]
    if (not isinstance(earned, (int, float)) or isinstance(earned, bool)
            or not math.isfinite(earned) or not 0 <= earned <= weight
            or (status == "fail" and earned > 0)
            or (status == "pass" and earned == 0 and weight > 0)):
        return "review_required", None
    return ("pass" if earned > 0 or weight == 0 and status == "pass" else "fail"), earned


def finalize_question_credit(item):
    item.setdefault("model_credit", {k: item.get(k) for k in ("status", "rationale", "points_earned")})
    status, earned = question_credit(item)
    if status == "pass" and _complete_income_confirmation(item):
        weight = item.get("points", item.get("points_available"))
        if earned < weight:
            item["income_credit_adjustment"] = {
                "original_points_earned": earned,
                "reason": "The verified income question and affirmative customer reply complete this requirement.",
            }
            earned = weight
    if status == "review_required" and item.get("status") != status:
        if credit_authorized(item):
            item["credit_validation"] = {
                "original_status": item.get("status"),
                "submitted_points_earned": item.get("points_earned"),
                "points_available": item.get("points", item.get("points_available")),
                "code": "invalid_earned_points",
            }
            item.setdefault("scoring_conflict", {"code": "invalid_earned_points", "weight": item.get("points", item.get("points_available")),
                                        "rejected_points": item.get("points_earned"), "rejected_status": item.get("status")})
            message = "Earned points conflict with the validated decision or calibration weight; review is required."
            hold(item, "credit_conflict", message)
            item["rationale"] = message
        else:
            hold(item, "role_uncertainty", "Located evidence does not establish authority for awarding points.")
    item.update(status=status, result=status.upper(), points_earned=earned)
    return item


def retain_model_credit(item, weight):
    """Capture before evidence/branch rules; diagnose without changing the award."""
    item.setdefault('model_credit', {k: item.get(k) for k in ('status', 'rationale', 'points_earned')})
    original = item['model_credit']
    if original.get('status') in {'pass', 'partial', 'fail'} and question_credit({**original, 'points': weight})[0] == 'review_required':
        item['scoring_conflict'] = {'code': 'invalid_earned_points', 'weight': weight,
            'rejected_points': original.get('points_earned'), 'rejected_status': original.get('status')}
        hold(item, 'credit_conflict', 'Original model points conflict with the authoritative weight or decision. Points remain pending.')
    return item
