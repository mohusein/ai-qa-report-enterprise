"""Replay question-credit changes locally against a saved evaluation snapshot.

python scripts/replay_agent_question_credit.py snapshot.json --policy-root /path/to/policy/checkout
No provider calls, database access, regrades, or production writes are performed.
Output contains criterion IDs, statuses and points; source text is never emitted.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path


def replay(evaluation, find_question, apply_credit, *, validate_branches, question_exclusions):
    grading = evaluation["grading"]
    segments = []
    recordings = evaluation["recordings"]
    if len(recordings) != 1:
        raise ValueError("This screenshot replay supports one recording only; no synthetic multi-recording clock is inferred")
    recording = recordings[0]
    metadata = json.loads(recording.get("metadata_json") or "{}")
    duration = metadata.get("audio_duration_seconds")
    for source in json.loads(recording.get("transcription_segments_json") or "[]"):
        turn = dict(source)
        for key, enclosing_key in (("ingestion_id", "ingestion_id"), ("recording_id", "record_id")):
            declared = turn.get(key)
            enclosing = recording[enclosing_key]
            if declared not in (None, "") and str(declared) != str(enclosing):
                raise ValueError(f"Segment {key} conflicts with enclosing recording provenance")
            if declared in (None, ""):
                turn[key] = enclosing
        segments.append(turn)

    answers = validate_branches(grading.get("branch_answers"), segments, duration)
    exclusions = question_exclusions(answers)

    before = grading["criteria"]
    after = copy.deepcopy(before)
    for item in after:
        if exclusions.get(item["criterion_id"]):
            item.update(status="not_applicable", points_earned=None)
            continue
        proof = find_question(item["criterion_id"], segments, duration)
        if proof:
            updated = apply_credit(item, proof)
            updated["points_earned"] = item["points"]
            item.clear()
            item.update(updated)
        elif item["status"] == "not_applicable" and item["criterion_id"] in exclusions:
            # A saved label is not proof of an exclusion under today's policy.
            item.update(status="review_required", points_earned=None)

    changes = [
        {"criterion_id": old["criterion_id"], "before": old["status"],
         "after": new["status"], "points_before": old.get("points_earned"),
         "points_after": new.get("points_earned")}
        for old, new in zip(before, after)
        if old["status"] != new["status"] or old.get("points_earned") != new.get("points_earned")
    ]

    def summary(criteria):
        applicable = [item for item in criteria if item["status"] != "not_applicable"]
        pending = [item["criterion_id"] for item in applicable if item["status"] == "review_required"]
        earned = sum(item.get("points_earned") or 0 for item in applicable)
        possible = sum(item["points"] for item in applicable)
        return {"earned_points": earned, "possible_points": possible,
                "pending_points": sum(item["points"] for item in applicable if item["status"] == "review_required"),
                "pending_criteria": pending,
                "numeric_score": None if pending or not possible else round(earned/possible*100, 2)}

    return {"evaluation_id": evaluation["evaluation_id"], "recording_id": recording["record_id"],
            "replay_type": "Saved grading plus deterministic question credit; no fresh model grading",
            "production_unchanged": True,
            "before": summary(before), "after": summary(after), "changes": changes,
            "verified_branch_answers": {key: answer["value"] for key, answer in answers.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--policy-root", required=True, type=Path)
    parser.add_argument("--evaluation-id", type=int, default=7609)
    args = parser.parse_args()
    sys.path.insert(0, str(args.policy_root.resolve()))
    from debt_question_credit import find_agent_question, apply_agent_question_credit, question_exclusions
    from program_calibration import validate_debt_branch_answers
    rows = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    evaluation = next(row for row in rows if row["evaluation_id"] == args.evaluation_id)
    print(json.dumps(replay(evaluation, find_agent_question, apply_agent_question_credit,
                           validate_branches=validate_debt_branch_answers,
                           question_exclusions=question_exclusions), indent=2))
