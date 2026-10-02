"""Validate grading evidence against real stored transcription segments."""
from __future__ import annotations

import re
from typing import Iterable
import math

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

    if maximum_duration is not None:
        if not math.isfinite(maximum_duration) or maximum_duration < 0:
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

        if not math.isfinite(start) or not math.isfinite(end):
            continue

        if start < 0 or end < start or (
            maximum_duration is not None
            and end > maximum_duration + 0.5
        ):
            continue

        speaker = str(raw.get("speaker_label") or raw.get("speaker") or "").strip()
        if not speaker or speaker.upper() in {"UNKNOWN", "NONE", "NULL"}:
            speaker = "Unknown Speaker"

        normalized.append({
            "start": start,
            "end": end,
            "text": str(raw["text"]).strip(),
            "speaker": speaker,
            "speaker_id": raw.get("speaker_id"),
            "speaker_role": raw.get("speaker_role"),
            "confidence": raw.get("confidence"),
            "ingestion_id": raw.get("ingestion_id"),
            "recording_id": raw.get("recording_id"),
            "recording_start_seconds": raw.get("recording_start_seconds", start),
        })

    return normalized

def locate_excerpt(
    excerpt: object,
    segments: list[dict],
    duration: object = None,
) -> list[dict]:
    """Locate one unambiguous quote using stored segment bounds."""
    words = _spoken(excerpt).split()
    if not words:
        return []

    # Short excerpts must be explicit monetary amounts.
    amount = re.fullmatch(
        r"(?:"
        r"\$\s*\d+(?:,\d{3})*(?:\.\d+)?"
        r"(?:\s*(?:k|thousand))?"
        r"|"
        r"\d+(?:,\d{3})*(?:\.\d+)?\s*(?:k|thousand)"
        r")",
        str(excerpt).strip(),
        flags=re.I,
    )
    if len(words) < 3 and amount is None:
        return []

    usable = normalize_segments(segments, duration)
    tokens = [_spoken(segment["text"]).split() for segment in usable]
    matches = {}

    for first in range(len(usable)):
        combined = []
        owners = []

        for last in range(first, min(first + 8, len(usable))):
            segment = usable[last]

            if last > first:
                previous = usable[last - 1]
                source = (
                    segment.get("ingestion_id"),
                    segment.get("recording_id"),
                )
                previous_source = (
                    previous.get("ingestion_id"),
                    previous.get("recording_id"),
                )

                # Joining segments requires a known, consistent source.
                if source != previous_source or source == (None, None):
                    break

                if segment["start"] < previous["start"]:
                    break

            combined.extend(tokens[last])
            owners.extend(
                (last, position)
                for position in range(len(tokens[last]))
            )

            for position in range(len(combined) - len(words) + 1):
                if combined[position:position + len(words)] != words:
                    continue

                first_token = owners[position]
                last_token = owners[position + len(words) - 1]
                key = (first_token, last_token)

                # Larger windows can rediscover the same occurrence.
                if key in matches:
                    continue

                selected = usable[first_token[0]:last_token[0] + 1]
                matches[key] = selected

                if len(matches) > 1:
                    return []

    if not matches:
        return []

    selected = next(iter(matches.values()))

    speakers = {segment["speaker"] for segment in selected}
    speaker_ids = {
        segment.get("speaker_id") for segment in selected
    }
    speaker_roles = {
        segment.get("speaker_role") or "unknown"
        for segment in selected
    }

    confidences = []
    for segment in selected:
        try:
            confidence = float(segment.get("confidence"))
        except (TypeError, ValueError):
            continue

        if math.isfinite(confidence):
            confidences.append(confidence)

    start = min(segment["start"] for segment in selected)
    end = max(segment["end"] for segment in selected)

    try:
        seek = float(selected[0].get("recording_start_seconds"))
    except (TypeError, ValueError):
        seek = None

    if seek is not None and (not math.isfinite(seek) or seek < 0):
        seek = None

    return [{
        "start_seconds": start,
        "end_seconds": end,
        "timestamp": format_timestamp(start, end),
        "speaker": (
            next(iter(speakers))
            if len(speakers) == 1 else "Unknown Speaker"
        ),
        "speaker_id": (
            next(iter(speaker_ids))
            if len(speaker_ids) == 1 else None
        ),
        "speaker_role": (
            next(iter(speaker_roles))
            if len(speaker_roles) == 1 else "unknown"
        ),
        "confidence": min(confidences) if confidences else None,
        "excerpt": str(excerpt).strip(),
        "ingestion_id": selected[0].get("ingestion_id"),
        "recording_id": selected[0].get("recording_id"),
        "seek_seconds": seek,
    }]


def validate_criterion_evidence(
    item: dict,
    segments: list[dict],
    duration: object = None,
) -> tuple[dict, str | None]:
    result = str(
        item.get("status") or item.get("result") or "review_required"
    ).strip().lower().replace(" ", "_")

    allowed_statuses = {
        "pass",
        "partial",
        "fail",
        "not_applicable",
        "review_required",
    }

    if result not in allowed_statuses:
        return {
            **item,
            "status": "review_required",
            "result": "REVIEW_REQUIRED",
            "evidence": [],
            "evidence_type": "INVALID",
            "evidence_verified": False,
            "evidence_validation_reason": (
                f"Unsupported criterion status: {result}"
            ),
        }, "invalid_status"

    reason = str(
        item.get("rationale") or item.get("reason") or ""
    ).strip()

    raw_evidence = item.get("evidence")
    excerpts = []

    if isinstance(raw_evidence, str):
        if raw_evidence.strip():
            excerpts.append(raw_evidence.strip())

    elif isinstance(raw_evidence, list):
        for value in raw_evidence:
            if not isinstance(value, dict):
                continue

            excerpt = str(value.get("excerpt") or "").strip()
            if excerpt:
                excerpts.append(excerpt)

    evidence = []

    for excerpt in excerpts:
        located = locate_excerpt(excerpt, segments, duration)

        if not located:
            return {
                **item,
                "status": "review_required",
                "result": "REVIEW_REQUIRED",
                "evidence": [],
                "evidence_type": "INVALID",
                "evidence_verified": False,
                "evidence_validation_reason": (
                    "Evidence excerpt could not be validated against "
                    "stored timestamped transcript segments."
                ),
            }, "excerpt_mismatch"

        evidence.extend(located)

    if result in {"pass", "partial"} and not evidence:
        return {
            **item,
            "status": "review_required",
            "result": "REVIEW_REQUIRED",
            "evidence": [],
            "evidence_type": "INVALID",
            "evidence_verified": False,
            "evidence_validation_reason": (
                "A positive criterion result requires "
                "validated timestamped evidence."
            ),
        }, "missing_positive_evidence"

    if result == "fail" and not evidence:
        return {
            **item,
            "status": "review_required",
            "result": "REVIEW_REQUIRED",
            "evidence": [],
            "reason": reason,
            "rationale": reason or "No supporting evidence was supplied.",
            "evidence_type": "ABSENCE",
            "evidence_verified": False,
            "evidence_validation_reason": (
                "An omission failure requires a separate check of "
                "criterion applicability and recording completeness."
            ),
        }, "unverified_omission"

    return {
        **item,
        "status": result,
        "result": result.upper(),
        "evidence": evidence,
        "evidence_type": "PRESENT" if evidence else "NONE",
        "evidence_verified": bool(evidence),
        "reason": reason,
    }, None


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
