"""Point-preserving question labels, applied after evidence and branch validation."""
import math


def question_credit(item):
    status = str(item.get("status") or "").lower()
    weight = item.get("points", item.get("points_available"))
    if status not in {"pass", "partial", "fail"}:
        return status, None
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
    status, earned = question_credit(item)
    if status == "review_required" and item.get("status") != status:
        item["rationale"] = "Earned points conflict with the validated decision or calibration weight; review is required."
    item.update(status=status, result=status.upper(), points_earned=earned)
    return item
