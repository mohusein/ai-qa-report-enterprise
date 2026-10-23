"""Point-preserving question labels, applied after evidence and branch validation."""
import math
from evidence_contract import credit_authorized, hold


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
    if status == "review_required" and item.get("status") != status:
        if credit_authorized(item):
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
