"""Revalidate saved decisions into a NEW local snapshot. No network or production writes.

Run with --grader-root pointing to the optional-timestamps implementation branch.
Never infer a prior pass from rationale prose or manufacture missing model quotes.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from collections import Counter


TIMING_CODES = {"excerpt_mismatch", "missing_positive_evidence", "empty_or_invalid_transcript"}


def prior_decision(item):
    income_completion = (item.get("criterion_id") == "DEBT_INCOME"
                         and item.get("status") in {"pass", "partial"}
                         and item.get("evidence_verified") is True
                         and isinstance(item.get("points_earned"), (int, float))
                         and 0 < item["points_earned"] < item.get("points", 0))
    if not income_completion and item.get("status") != "review_required":
        return None
    validation = item.get("evidence_validation") or {}
    reason = " ".join(str(item.get(key) or "") for key in
                      ("evidence_validation_reason", "evidence_validation_warning"))
    code = item.get("evidence_validation_code") or validation.get("code")
    if not income_completion and code not in TIMING_CODES and "timestamp" not in reason.lower():
        return None
    status = item["status"] if income_completion else item.get("pre_validation_status") or validation.get("original_status")
    if status not in {"pass", "partial", "fail"} or item.get("branch_blockers"):
        return None
    semantic = item.get("semantic_validation")
    if semantic is not None and semantic.get("supported") is not True:
        return None
    if item.get("rule_validation", {}).get("status") == "unresolved":
        return None
    quote = item.get("evidence") if income_completion else item.get("original_evidence") or item.get("unverified_evidence")
    if not quote:
        return None
    candidate = {**item, "status": status, "result": status.upper(), "evidence": quote}
    # Recompute a review placeholder, but retain any explicitly preserved credit.
    if candidate.get("points_earned") in (None, 0):
        candidate.pop("points_earned", None)
    candidate.pop("evidence_validation_warning", None)
    return candidate


def regrade(grade, segments, transcript, duration, validate, finalize, determine, credit):
    result = copy.deepcopy(grade)
    changes = []
    for index, item in enumerate(result.get("criteria", [])):
        candidate = prior_decision(item)
        if candidate is None:
            continue
        validated, error = validate(candidate, segments, duration, transcript=transcript)
        if error:
            continue
        validated = finalize(validated)
        if validated["status"] == "review_required":
            continue
        if (validated["status"] == item.get("status")
                and validated["points_earned"] == item.get("points_earned")):
            continue
        result["criteria"][index] = validated
        changes.append({"criterion_id": item.get("criterion_id") or item.get("key"),
                        "before_status": item["status"], "after_status": validated["status"],
                        "points_before": item.get("points_earned") or 0,
                        "points_after": validated["points_earned"],
                        "timestamp_verified": validated.get("timestamp_verified", False)})
    if not changes:
        return result, changes
    criteria = result["criteria"]
    # Preserve call-level review flags that are not representations of criteria.
    identifiers = {x.get("criterion_id") or x.get("key") for x in criteria}
    reviews = [x for x in grade.get("review_flags", [])
               if (x.get("criterion_id") or x.get("key")) not in identifiers]
    reviews.extend(x for x in criteria if x["status"] == "review_required")
    applicable = [x for x in criteria if x["status"] != "not_applicable"
                  and float(x.get("points", x.get("points_available", 0))) > 0]
    available = sum(float(x.get("points", x.get("points_available", 0))) for x in applicable)
    earned = sum(float(x.get("points_earned") or 0) if "points_earned" in x else
                 float(x.get("points", x.get("points_available", 0))) *
                 {"pass": 1, "partial": .5}.get(x["status"], 0) for x in applicable)
    score = None if reviews or available <= 0 else round(earned / available * 100, 2)
    overall = "REVIEW_REQUIRED" if reviews else determine(
        score, approved_auto_fail=grade.get("approved_auto_fail") is True)
    result.update(score=score, overall_status=overall, pass_rate_credit=credit(overall),
                  review_required=overall == "REVIEW_REQUIRED", review_flags=reviews,
                  passed_requirements=[x for x in criteria if x["status"] == "pass"],
                  not_applicable_requirements=[x for x in criteria if x["status"] == "not_applicable"],
                  coaching_issues=[x for x in criteria if x.get("severity") == "coaching"
                                   and x["status"] in {"partial", "fail"}],
                  critical_failures=[x for x in criteria if x["status"] == "fail"
                                     and x.get("severity") == "critical"],
                  points_earned=earned, points_available=available,
                  grading_version="transcript-evidence-optional-timestamps-v1",
                  summary=f"Local transcript-evidence regrade: {overall}. "
                          f"Earned {earned:g}/{available:g} points; {len(reviews)} unresolved criteria.",
                  local_regrade={"method": "revalidate_preserved_decisions", "changes": changes})
    return result, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--grader-root", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output must be a NEW directory; preserve previous results.")
    sys.path.insert(0, str(args.grader_root.resolve()))
    from evidence_timestamps import validate_criterion_evidence
    from criterion_credit import finalize_question_credit
    from final_result import determine_final_result, pass_rate_credit

    raw = args.source.read_bytes()
    snapshot = json.loads(raw)
    recordings = {}
    for recording in snapshot["recordings"]:
        recordings.setdefault(recording.get("call_group_id"), []).append(recording)
    human_review_ids = {r["evaluation_id"] for r in snapshot.get("reviews", [])}
    args.output.mkdir(parents=True)
    conn = sqlite3.connect(args.output / "regraded-calls.private.sqlite")
    conn.executescript("""
        CREATE TABLE Evaluations(evaluation_id INTEGER PRIMARY KEY, original_json TEXT NOT NULL,
                                 regraded_json TEXT NOT NULL, changes_json TEXT NOT NULL);
        CREATE TABLE GradeHistory(evaluation_id INTEGER PRIMARY KEY, snapshot_json TEXT NOT NULL);
        CREATE TABLE Audit(evaluation_id INTEGER PRIMARY KEY, disposition TEXT NOT NULL);
    """)
    totals = Counter()
    changed_calls = []
    outcomes = Counter()
    for row in snapshot["evaluations"]:
        evaluation_id = row["evaluation_id"]
        totals["evaluations_scanned"] += 1
        if (evaluation_id in human_review_ids or row.get("reviewed_by") or row.get("reviewed_at")):
            totals["human_reviews_preserved"] += 1
            conn.execute("INSERT INTO Audit VALUES (?,?)", (evaluation_id, "human_review_preserved"))
            continue
        grade = row.get("grading_json")
        grade = json.loads(grade) if isinstance(grade, str) else grade
        if not isinstance(grade, dict):
            conn.execute("INSERT INTO Audit VALUES (?,?)", (evaluation_id, "missing_grade"))
            continue
        if not any(prior_decision(item) for item in grade.get("criteria", [])):
            totals["no_recoverable_saved_decision"] += 1
            conn.execute("INSERT INTO Audit VALUES (?,?)", (evaluation_id, "no_recoverable_saved_decision"))
            continue
        totals["calls_revalidated"] += 1
        segments = []
        # Per-recording quotes retain recording identity; do not create cross-file exchanges.
        for recording in sorted(recordings.get(row.get("call_group_id"), []),
                                key=lambda x: x.get("ingestion_id") or 0):
            turns = recording.get("transcription_segments_json") or []
            turns = json.loads(turns) if isinstance(turns, str) else turns
            for turn in turns:
                segments.append({**turn, "ingestion_id": recording.get("ingestion_id"),
                                 "recording_id": recording.get("record_id") or recording.get("recording_id")})
        after, changes = regrade(grade, segments, row.get("transcription_text") or "",
                                grade.get("combined_timeline_seconds") or row.get("duration_seconds"),
                                validate_criterion_evidence, finalize_question_credit,
                                determine_final_result, pass_rate_credit)
        disposition = "changed" if changes else "still_unresolved"
        totals[disposition] += 1
        conn.execute("INSERT INTO Audit VALUES (?,?)", (evaluation_id, disposition))
        if changes:
            original = json.dumps(row, ensure_ascii=False)
            local_row = {**row, "grading_json": json.dumps(after, ensure_ascii=False),
                         "qa_score": after["score"], "overall_status": after["overall_status"],
                         "pass_rate_credit": after["pass_rate_credit"], "qa_summary": after["summary"],
                         "grading_version": after["grading_version"]}
            conn.execute("INSERT INTO Evaluations VALUES (?,?,?,?)",
                         (evaluation_id, original, json.dumps(local_row, ensure_ascii=False), json.dumps(changes)))
            conn.execute("INSERT INTO GradeHistory VALUES (?,?)", (evaluation_id, original))
            gained = sum(x["points_after"] - x["points_before"] for x in changes)
            totals["criteria_updated"] += len(changes)
            totals["criteria_resolved"] += sum(x["before_status"] == "review_required" for x in changes)
            totals["points_restored"] += gained
            outcomes[after["overall_status"]] += 1
            changed_calls.append({"evaluation_id": evaluation_id, "before": row["overall_status"],
                                  "after": after["overall_status"], "score": after["score"],
                                  "points_restored": gained, "changes": changes})
    conn.commit()
    assert conn.execute("SELECT count(*) FROM GradeHistory").fetchone()[0] == totals["changed"]
    conn.close()
    summary = {**totals, "changed_call_outcomes": dict(outcomes),
               "source_sha256": hashlib.sha256(raw).hexdigest(),
               "method": "local replay of preserved model decisions and original evidence",
               "remote_writes": False, "model_requests": 0,
               "limitation": "Lost quotes, unresolved model decisions, semantic failures and human reviews stay unchanged."}
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (args.output / "changed-calls.private.json").write_text(json.dumps(changed_calls, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
