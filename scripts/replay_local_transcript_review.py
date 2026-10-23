"""Apply source-cited local adjudications through the official evidence scorer.

No model requests, remote writes, source edits or human-review overwrites.
The JSON review is an explicit local judgement, not a fresh provider response.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def reviewed_decisions(snapshot, review, profile):
    row = snapshot["evaluation"]
    if (snapshot.get("reviews") or row.get("reviewed_by") or row.get("reviewed_at")):
        raise ValueError("Existing human reviews must be preserved.")
    if row["evaluation_id"] != review["evaluation_id"]:
        raise ValueError("Review and source evaluation IDs differ.")
    grade = row["grading_json"]
    grade = json.loads(grade) if isinstance(grade, str) else grade
    if (grade.get("call_type") != "COMPLETE_CALL" or grade.get("is_gradable") is not True
            or grade.get("audio_validation_status") != "valid"):
        raise ValueError("A complete, gradable source evaluation is required.")
    records = snapshot["recordings"]
    if len(records) != 1 or records[0].get("transcription_status") != "completed":
        raise ValueError("This replay requires one complete stored recording.")
    record = records[0]
    if record.get("call_group_id") != row.get("call_group_id"):
        raise ValueError("Recording belongs to a different call.")
    turns = record["transcription_segments_json"]
    turns = json.loads(turns) if isinstance(turns, str) else turns
    segments = [dict(turn, ingestion_id=record["ingestion_id"],
                     recording_id=record.get("record_id") or record.get("recording_id"))
                for turn in turns]
    items = deepcopy(grade["criteria"])
    by_id = {item["criterion_id"]: item for item in items}
    if len(by_id) != len(items):
        raise ValueError("Duplicate source criterion IDs.")
    active = {criterion.criterion_id: criterion for criterion in profile.criteria}
    if set(active) != set(by_id):
        raise ValueError("Source criteria differ from the active calibration.")
    seen = set()
    for decision in review["decisions"]:
        key = decision["criterion_id"]
        if key in seen or key not in active:
            raise ValueError("Duplicate or unknown adjudicated criterion.")
        seen.add(key)
        item = by_id[key]
        if item["status"] != decision["expected_status"] or item["status"] != "review_required":
            raise ValueError("The prior criterion is not the expected unresolved decision.")
        if decision["rubric_rule"] != item["rule"] or item["rule"] != active[key].rule:
            raise ValueError("The adjudication must use the unchanged active rule.")
        indexes = decision["source_segment_indexes"]
        if (not indexes or len(set(indexes)) != len(indexes)
                or indexes != sorted(indexes)
                or any(type(index) is not int or not 0 <= index < len(segments) for index in indexes)):
            raise ValueError("Evidence requires ordered, unique stored source indexes.")
        if not str(decision.get("rationale") or "").strip():
            raise ValueError("Every adjudication needs its source-based reasoning.")
        # This authorized, source-bound adjudication is a new decision. Preserve
        # prior credit diagnostics, but do not make them the new submission.
        prior_credit = {key: deepcopy(item[key]) for key in
                        ('status', 'points_earned', 'rationale', 'model_credit', 'scoring_conflict', 'credit_validation')
                        if key in item}
        for key in ('model_credit', 'scoring_conflict', 'credit_validation', 'hold_reasons',
                    'evidence_contract_version', 'evidence_location_status', 'role_authority_status',
                    'decision_support_status', 'evidence_verified', 'evidence_validation_reason',
                    'evidence_validation_code', 'evidence_validation_details', 'evidence_validation_warning',
                    'unverified_evidence', 'original_evidence', 'pre_validation_status',
                    'branch_blockers', 'semantic_validation', 'rule_validation', 'applicability_proof',
                    'rule_credit_adjustment', 'income_credit_adjustment'):
            item.pop(key, None)
        item.update(status=decision["status"], points_earned=decision["points_earned"],
                    evidence=[{"excerpt": segments[index]["text"], "segment_index": index}
                              for index in indexes],
                    rationale=decision["rationale"], prior_credit=prior_credit,
                    local_adjudication={"reviewer": review["reviewer"],
                                        "source_segment_indexes": indexes})
    metadata = {
        "timestamp_segments": segments, "transcript_complete": True,
        "transcript_status": "completed", "audio_usable": True,
        "audio_validation_status": grade["audio_validation_status"],
        "audio_duration_seconds": grade.get("audio_duration_seconds"),
        "combined_timeline_seconds": grade.get("combined_timeline_seconds"),
    }
    return grade, {"criteria": items, "branch_answers": deepcopy(grade.get("branch_answers", {}))}, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output must be a new directory; existing results stay preserved.")
    source_bytes = args.source.read_bytes()
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    review = json.loads(args.review.read_text(encoding="utf-8"))
    if source_sha != review["source_sha256"]:
        parser.error("Source changed after the transcript adjudication.")
    snapshot = json.loads(source_bytes)
    from calibration_profiles import PROFILES
    from program_calibration import score_program_decisions
    row = snapshot["evaluation"]
    stored = row["grading_json"]
    stored = json.loads(stored) if isinstance(stored, str) else stored
    before, decisions, metadata = reviewed_decisions(snapshot, review, PROFILES[stored["program"]])
    grade = score_program_decisions(row["transcription_text"], metadata, decisions,
                                   program=before["program"], call_type=before["call_type"],
                                   confidence=before.get("confidence", 1.0))
    grade.update(model_name="local-transcript-review",
                 local_transcript_review={"reviewer": review["reviewer"],
                     "source_sha256": source_sha, "original_model_name": before.get("model_name"),
                     "method": "source-cited local adjudication through official evidence and scoring gates",
                     "model_requests": 0, "remote_writes": False})
    revised = {**row, "grading_json": json.dumps(grade, ensure_ascii=False),
               "qa_score": grade["score"], "overall_status": grade["overall_status"],
               "pass_rate_credit": grade["pass_rate_credit"], "qa_summary": grade["summary"],
               "qa_feedback": grade["summary"], "grading_version": grade["grading_version"],
               "model_name": grade["model_name"]}
    summary = {"evaluation_id": row["evaluation_id"], "before": before["overall_status"],
               "after": grade["overall_status"], "score": grade["score"],
               "passed_criteria": sum(x["status"] == "pass" for x in grade["criteria"]),
               "excluded_criteria": sum(x["status"] == "not_applicable" for x in grade["criteria"]),
               "remaining_holds": [x["criterion_id"] for x in grade["criteria"] if x["status"] == "review_required"],
               "criteria": [{"criterion_id": d["criterion_id"], "before_status": "review_required",
                             "after_status": next(x["status"] for x in grade["criteria"] if x["criterion_id"] == d["criterion_id"]),
                             "source_segment_indexes": d["source_segment_indexes"], "reason": d["rationale"]}
                            for d in review["decisions"]],
               "source_sha256": source_sha, "original_grade_preserved": True,
               "transcript_and_source_roles_unchanged": True, "model_requests": 0, "remote_writes": False}
    args.output.mkdir(parents=True)
    with sqlite3.connect(args.output / "call-review.private.sqlite") as conn:
        conn.executescript("CREATE TABLE Evaluation(evaluation_id INTEGER PRIMARY KEY, snapshot_json TEXT);"
                           "CREATE TABLE GradeHistory(evaluation_id INTEGER PRIMARY KEY, snapshot_json TEXT);")
        conn.execute("INSERT INTO Evaluation VALUES (?,?)", (row["evaluation_id"], json.dumps(revised, ensure_ascii=False)))
        conn.execute("INSERT INTO GradeHistory VALUES (?,?)", (row["evaluation_id"], json.dumps(row, ensure_ascii=False)))
    for name, data in (("summary.json", summary), ("after.private.json", revised),
                       ("adjudication.private.json", review)):
        (args.output / name).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    assert hashlib.sha256(args.source.read_bytes()).hexdigest() == source_sha
    print(json.dumps({key: summary[key] for key in ("evaluation_id", "before", "after", "score",
                                                  "passed_criteria", "excluded_criteria", "remaining_holds", "remote_writes")}))


if __name__ == "__main__":
    main()
