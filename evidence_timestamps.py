"""Validate grading evidence against real stored transcription segments."""
from __future__ import annotations

import re
from typing import Iterable


def _spoken(value: object) -> str:
    text = str(value or "")
    text = re.sub(r"^\s*(?:speaker\s+[^:]+|agent|customer|unknown speaker)\s*:\s*", "", text, flags=re.I)
    return " ".join(re.findall(r"[a-z0-9']+", text.casefold()))


def format_timestamp(start: float, end: float) -> str:
    def clock(value: float) -> str:
        seconds = max(0, int(value))
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
    return f"{clock(start)}–{clock(end)}"


def normalize_segments(raw_segments: Iterable[dict], duration: object = None) -> list[dict]:
    try:
        maximum_duration = float(duration) if duration not in (None, "") else None
    except (TypeError, ValueError):
        maximum_duration = None
    normalized = []
    for raw in raw_segments or []:
        if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
            continue
        try:
            start = float(raw.get("start"))
            end = float(raw.get("end"))
        except (TypeError, ValueError):
            continue
        if start < 0 or end < start or (maximum_duration is not None and end > maximum_duration + 0.5):
            continue
        speaker = str(raw.get("speaker_label") or raw.get("speaker") or "").strip()
        if not speaker or speaker.upper() in {"UNKNOWN", "NONE", "NULL"}:
            speaker = "Unknown Speaker"
        normalized.append({"start": start, "end": end, "text": str(raw["text"]).strip(), "speaker": speaker,
                           "speaker_id": raw.get("speaker_id"), "speaker_role": raw.get("speaker_role"),
                           "confidence": raw.get("confidence"),
                           "ingestion_id": raw.get("ingestion_id"), "recording_id": raw.get("recording_id"),
                           "recording_start_seconds": raw.get("recording_start_seconds", start)})
    return normalized


def locate_excerpt(excerpt: object, segments: list[dict], duration: object = None) -> list[dict]:
    """Return real segment bounds containing an exact spoken excerpt."""
    needle = _spoken(excerpt)
    if not needle:
        return []
    words = needle.split()

    if len(words) < 3:
        return []

    usable = normalize_segments(segments, duration)
    for window_size in range(1, min(len(usable), 8) + 1):
        for start_index in range(0, len(usable) - window_size + 1):
            end_index = start_index + window_size - 1
            combined = " ".join(item["text"] for item in usable[start_index:end_index + 1])
            haystack = _spoken(combined)
            if needle in haystack:
                selected = usable[start_index:end_index + 1]
                speakers = {item["speaker"] for item in selected}
                speaker_ids = {item.get("speaker_id") for item in selected if item.get("speaker_id")}
                speaker_roles = {item.get("speaker_role") for item in selected if item.get("speaker_role")}
                start = selected[0]["start"]
                end = selected[-1]["end"]
                return [{
                    "start_seconds": start,
                    "end_seconds": end,
                    "timestamp": format_timestamp(start, end),
                    "speaker": speakers.pop() if len(speakers) == 1 else "Unknown Speaker",
                    "speaker_id": speaker_ids.pop() if len(speaker_ids) == 1 else None,
                    "speaker_role": speaker_roles.pop() if len(speaker_roles) == 1 else "unknown",
                    "confidence": min(
                        (float(item["confidence"]) for item in selected if item.get("confidence") is not None),
                        default=None,
                    ),
                    "excerpt": str(excerpt).strip(),
                    "ingestion_id": selected[0].get("ingestion_id"),
                    "recording_id": selected[0].get("recording_id"),
                    "seek_seconds": float(selected[0].get("recording_start_seconds") or 0),
                }]
            if len(haystack) > len(needle) * 4 + 300:
                break
    return []


def validate_criterion_evidence(item: dict, segments: list[dict], duration: object = None) -> tuple[dict, str | None]:
    result = str(item.get("status") or item.get("result") or "review_required").strip().lower().replace(" ", "_")
    raw_evidence = item.get("evidence")
    excerpts: list[str] = []
    if isinstance(raw_evidence, str) and raw_evidence.strip():
        excerpts = [raw_evidence.strip()]
    elif isinstance(raw_evidence, list):
        excerpts = [str(value.get("excerpt") or "").strip() for value in raw_evidence if isinstance(value, dict) and str(value.get("excerpt") or "").strip()]

    evidence = []
    for excerpt in excerpts:
        located = locate_excerpt(excerpt, segments, duration)
        if not located:
            return {**item, "status": "review_required", "result": "REVIEW_REQUIRED", "evidence": [],
                    "evidence_type": "INVALID", "evidence_verified": False,
                    "evidence_validation_reason": "Evidence excerpt was not found in any referenced timestamped transcript segment."}, "excerpt_mismatch"
        evidence.extend(located)

    if result in {"pass", "partial"} and not evidence:
        return {**item, "status": "review_required", "result": "REVIEW_REQUIRED", "evidence": [],
                "evidence_type": "INVALID", "evidence_verified": False,
                "evidence_validation_reason": "A positive criterion result requires validated timestamped evidence."}, "missing_positive_evidence"
    if result == "fail" and not evidence:
        reason = str(item.get("rationale") or item.get("reason") or "").strip()
        if not reason:
            reason = "Required statement was not found in the complete transcript."
        return {**item, "status": "fail", "result": "FAIL", "evidence": [], "reason": reason,
                "rationale": reason, "evidence_type": "ABSENCE", "evidence_verified": True}, None
    return {**item, "status": result, "result": result.upper(), "evidence": evidence,
            "evidence_type": "PRESENT", "evidence_verified": True,
            "reason": str(item.get("rationale") or item.get("reason") or "").strip()}, None


def validate_criteria(criteria: Iterable[dict], segments: list[dict], duration: object = None) -> tuple[list[dict], list[str]]:
    validated, errors = [], []
    for item in criteria or []:
        if not isinstance(item, dict):
            continue
        value, error = validate_criterion_evidence(item, segments, duration)
        validated.append(value)
        if error:
            errors.append(f"{item.get('criterion_id') or item.get('key') or 'unknown'}:{error}")
    return validated, errors
