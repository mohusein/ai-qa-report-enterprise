"""Read-only Blue/XFER inventory. Reports contain IDs and counts, never call content."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audio_validation import probe_audio_format, _ffmpeg_binary
from calibration_profiles.debt import PROFILE
from calibration_routing import select_calibration
from db import get_connection


def mapping(row):
    return row.as_dict() if hasattr(row, "as_dict") else dict(row)


def object_json(value, fallback):
    try:
        result = json.loads(value) if isinstance(value, str) else value
        return result if isinstance(result, type(fallback)) else fallback
    except (ValueError, TypeError):
        return fallback


def transcript_issues(row, duration):
    issues = []
    text = str(row.get("transcription_text") or "").strip()
    raw = object_json(row.get("transcription_segments_json"), [])
    if not text:
        issues.append("missing_text")
    if not raw:
        return issues + ["missing_timestamp_segments"]
    ends, segment_text = [], []
    for item in raw:
        if not isinstance(item, dict):
            issues.append("corrupt_segment")
            continue
        words = str(item.get("text") or item.get("content") or item.get("utterance") or "").strip()
        try:
            start = float(item.get("start_seconds", item.get("start")))
            end = float(item.get("end_seconds", item.get("end")))
            if not all(math.isfinite(x) for x in (start, end)) or start < 0 or end <= start or (duration and end > duration + 1):
                raise ValueError()
            ends.append(end)
        except (ValueError, TypeError):
            issues.append("invalid_segment_times")
        if not words:
            issues.append("empty_segment_text")
        segment_text.append(words)
    if text and segment_text:
        def tokens(value):
            value = re.sub(r"(?im)^\s*(?:speaker\s+[^:]+|agent|customer|homeowner|banker|unknown speaker)\s*:\s*", "", value)
            return re.findall(r"[a-z0-9']+", value.lower())
        original, segmented = tokens(text), tokens(" ".join(segment_text))
        if len(segmented) < .85 * len(original):
            issues.append("segment_text_incomplete")
        if original and segmented:
            common = sum((Counter(original) & Counter(segmented)).values())
            if common / max(len(original), len(segmented)) < .8:
                issues.append("text_segment_mismatch")
    if duration and ends and duration - max(ends) > max(30, duration * .2):
        # A long silent hold is possible; this is a validation flag, not a claim
        # that speech was omitted. Audio review/retranscription must resolve it.
        issues.append("unverified_audio_tail")
    metadata = object_json(row.get("metadata_json"), {})
    if metadata.get("transcript_complete") is False or metadata.get("recording_incomplete") is True:
        issues.append("source_marks_incomplete")
    return sorted(set(issues))


def inspect_recording(row):
    result = {"ingestion_id": row["ingestion_id"], "audio_status": "missing", "duration_seconds": None}
    stored = Path(row.get("local_path") or "/nonexistent")
    candidates = [stored]
    if str(stored).startswith("/home/jason/qa-report/ingested_audio/"):
        candidates.append(Path("/app/ingested_audio") / stored.relative_to("/home/jason/qa-report/ingested_audio"))
    path = next((p for p in candidates if p.is_file() and p.stat().st_size), None)
    if path:
        try:
            probe = probe_audio_format(path)
            result["duration_seconds"] = probe.duration_seconds
            if probe.duration_seconds <= 0:
                result["audio_status"] = "zero_duration"
            else:
                decoded = subprocess.run(
                    [_ffmpeg_binary("ffmpeg"), "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],
                    capture_output=True, timeout=120,
                )
                result["audio_status"] = "playable" if decoded.returncode == 0 else "decode_failed"
        except Exception as exc:
            result["audio_status"] = "validation_" + type(exc).__name__
    result["transcript_issues"] = transcript_issues(row, result["duration_seconds"])
    result["transcription_provider"] = row.get("transcription_provider")
    result["transcription_model"] = row.get("transcription_model")
    return result


def main(output):
    conn = get_connection()
    try:
        recordings = [mapping(r) for r in conn.execute("SELECT * FROM IngestedRecordings WHERE source='vicidial_blue' ORDER BY call_started_at,ingestion_id").fetchall()]
        evaluations = [mapping(r) for r in conn.execute("SELECT * FROM CallEvaluations WHERE source_dialer='vicidial_blue' ORDER BY call_date,evaluation_id").fetchall()]
        memberships = [mapping(r) for r in conn.execute("SELECT m.call_group_id,r.* FROM CallGroupRecordings m JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id WHERE m.call_group_id IN (SELECT call_group_id FROM CallEvaluations WHERE source_dialer='vicidial_blue')").fetchall()]
    finally:
        conn.close()
    grouped = {}
    for row in memberships:
        grouped.setdefault(row["call_group_id"], []).append(row)
    manifest = []
    for evaluation in evaluations:
        members = grouped.get(evaluation["call_group_id"], [])
        reasons, routes = [], []
        if evaluation.get("disposition") != "XFER":
            reasons.append("evaluation_not_xfer")
        if not members:
            reasons.append("no_group_recordings")
        for member in members:
            if member.get("source") != "vicidial_blue" or member.get("raw_disposition") != "XFER":
                reasons.append("group_contains_other_source_or_disposition")
            md = object_json(member.get("metadata_json"), {})
            if any(str(md.get(key) or "").upper() == "IDR" for key in ("source_program", "database_program", "program")):
                reasons.append("idr_program")
            md["source_dialer"] = member.get("source")
            route = select_calibration(md, "")
            routes.append(route.get("calibration_selection_method"))
            if route.get("source_dialer") != "vicidial_blue" or route.get("selected_calibration") != "DEBT":
                reasons.append("routing_not_blue_debt")
        manifest.append({
            "evaluation_id": evaluation["evaluation_id"], "call_date": evaluation.get("call_date"),
            "eligible": not reasons, "exclusion_reasons": sorted(set(reasons)),
            "recording_ids": [r["ingestion_id"] for r in members],
            "routing_methods": sorted(set(str(r) for r in routes)),
            "current_rubric": evaluation.get("rubric_version"),
            "requires_current_version": evaluation.get("rubric_version") != PROFILE.version,
            "manual_decision": evaluation.get("decision_source") == "manual",
        })
    eligible_recordings = [r for r in recordings if r.get("raw_disposition") == "XFER"]
    checks = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for check in pool.map(inspect_recording, eligible_recordings):
            checks.append(check)
            if len(checks) % 200 == 0:
                print(json.dumps({"validated_recordings": len(checks), "total": len(eligible_recordings)}), flush=True)
    summary = {
        "created_at": datetime.now(timezone.utc).isoformat(), "read_only": True,
        "calibration": "DEBT", "calibration_version": PROFILE.version,
        "calibration_sha256": hashlib.sha256(Path(sys.modules[PROFILE.__class__.__module__].__file__).with_name("debt.py").read_bytes()).hexdigest(),
        "blue_recordings": len(recordings), "xfer_recordings": len(eligible_recordings),
        "excluded_dispositions": dict(Counter(r.get("raw_disposition") for r in recordings if r.get("raw_disposition") != "XFER")),
        "blue_evaluations": len(evaluations), "eligible_evaluations": sum(x["eligible"] for x in manifest),
        "eligible_needing_version": sum(x["eligible"] and x["requires_current_version"] for x in manifest),
        "eligible_manual_decisions": sum(x["eligible"] and x["manual_decision"] for x in manifest),
        "selection_exclusions": dict(Counter(reason for x in manifest for reason in x["exclusion_reasons"])),
        "routing_methods": dict(Counter(method for x in manifest for method in x["routing_methods"])),
        "audio_checks": dict(Counter(x["audio_status"] for x in checks)),
        "transcript_validation_flags": dict(Counter(reason for x in checks for reason in x["transcript_issues"])),
        "transcripts_requiring_validation_or_retranscription": sum(bool(x["transcript_issues"]) for x in checks),
    }
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps({"summary": summary, "evaluations": manifest, "recordings": checks}, indent=2))
    destination.chmod(0o600)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    main(parser.parse_args().output)
