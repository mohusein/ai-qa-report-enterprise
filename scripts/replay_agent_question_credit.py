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


def replay(evaluation, find_question, apply_credit):
    grading = evaluation["grading"]
    segments = []
    recordings = evaluation["recordings"]
    if len(recordings) != 1:
        raise ValueError("This screenshot replay supports one recording only; no synthetic multi-recording clock is inferred")
    recording = recordings[0]
    metadata = json.loads(recording.get("metadata_json") or "{}")
    duration = metadata.get("audio_duration_seconds")
    for source in json.loads(recording.get("transcription_segments_json") or "[]"):
        segments.append({**source, "ingestion_id": recording["ingestion_id"],
                         "recording_id": recording["record_id"]})

    before = grading["criteria"]
    after = copy.deepcopy(before)
    changes = []
    for item in after:
        if item["status"] == "not_applicable":
            continue
        proof = find_question(item["criterion_id"], segments, duration)
        if proof:
            updated = apply_credit(item, proof)
            updated["points_earned"] = item["points"]
            if item["status"] != "pass" or item.get("points_earned") != item["points"]:
                changes.append({"criterion_id": item["criterion_id"], "before": item["status"],
                                "after": "pass", "points_before": item.get("points_earned"),
                                "points_after": item["points"]})
            item.clear()
            item.update(updated)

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
            "branch_answers_unchanged": {key: answer["value"] for key, answer in grading.get("branch_answers", {}).items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--policy-root", required=True, type=Path)
    parser.add_argument("--evaluation-id", type=int, default=7609)
    args = parser.parse_args()
    sys.path.insert(0, str(args.policy_root.resolve()))
    from debt_question_credit import find_agent_question, apply_agent_question_credit
    rows = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    evaluation = next(row for row in rows if row["evaluation_id"] == args.evaluation_id)
    print(json.dumps(replay(evaluation, find_agent_question, apply_agent_question_credit), indent=2))
