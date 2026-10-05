"""Validate grading evidence against real stored transcription segments."""
from __future__ import annotations

import re
from typing import Any, Iterable
import math

def _spoken(value: object) -> str:
    text: str = str(value or "")
    text = re.sub(r"^\s*(?:speaker\s+[^:]+|agent|customer|homeowner|banker|unknown speaker)\s*:\s*", "", text, flags=re.I)
    return " ".join(re.findall(r"[a-z0-9']+", text.casefold()))


def format_timestamp(start: float, end: float) -> str:
    def clock(value: float) -> str:
        seconds: int = max(0, int(value))
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
    return f"{clock(start)}–{clock(end)}"


def normalize_segments(raw_segments: Iterable[dict], duration: object = None) -> list[dict]:
    try:
        maximum_duration: float | None = float(duration) if duration not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        maximum_duration = None

    if maximum_duration is not None:
        if not math.isfinite(maximum_duration) or maximum_duration < 0:
            maximum_duration = None

    normalized: list[dict] = []
    for source_index, raw in enumerate(raw_segments or []):
        if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
            continue

        try:
            raw_start: Any = raw.get("start")
            if raw_start is None:
                raw_start = raw.get("start_seconds")
            raw_end: Any = raw.get("end")
            if raw_end is None:
                raw_end = raw.get("end_seconds")
            start: float = float(raw_start)
            end: float = float(raw_end)
        except (TypeError, ValueError, OverflowError):
            continue

        if not math.isfinite(start) or not math.isfinite(end):
            continue

        if start < 0 or end < start or (
            maximum_duration is not None
            and end > maximum_duration + 0.5
        ):
            continue

        speaker: str = str(raw.get("speaker_label") or raw.get("speaker") or "").strip()
        if not speaker or speaker.upper() in {"UNKNOWN", "NONE", "NULL"}:
            speaker = "Unknown Speaker"

        normalized.append({
            "_source_index": source_index,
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
    words: list[str] = _spoken(excerpt).split()
    if not words:
        return []

    # Short excerpts must be explicit monetary amounts.
    amount: re.Match[str] | None = re.fullmatch(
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

    usable: list[dict] = normalize_segments(segments, duration)
    tokens: list[list[str]] = [_spoken(segment["text"]).split() for segment in usable]
    matches: dict[tuple[tuple[int, int], tuple[int, int]], list[dict]] = {}

    for first in range(len(usable)):
        combined: list[str] = []
        owners: list[tuple[int, int]] = []

        for last in range(first, min(first + 8, len(usable))):
            segment: dict = usable[last]

            if last > first:
                previous: dict = usable[last - 1]
                source: tuple[Any, Any] = (
                    segment.get("ingestion_id"),
                    segment.get("recording_id"),
                )
                previous_source: tuple[Any, Any] = (
                    previous.get("ingestion_id"),
                    previous.get("recording_id"),
                )

                # Joining segments requires a known, consistent source.
                if source != previous_source or all(value in (None, "") for value in source):
                    break

                # Never bridge a row discarded for invalid text or timestamps.
                if segment["_source_index"] != previous["_source_index"] + 1:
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

                first_token: tuple[int, int] = owners[position]
                last_token: tuple[int, int] = owners[position + len(words) - 1]
                key: tuple[tuple[int, int], tuple[int, int]] = (first_token, last_token)

                # Larger windows can rediscover the same occurrence.
                if key in matches:
                    continue

                selected: list[dict] = usable[first_token[0]:last_token[0] + 1]
                matches[key] = selected

                if len(matches) > 1:
                    return []

    if not matches:
        return []

    selected = next(iter(matches.values()))

    speakers: set[str] = {segment["speaker"] for segment in selected}
    speaker_ids: set[Any] = {
        segment.get("speaker_id") for segment in selected
    }
    speaker_roles: set[Any] = {
        segment.get("speaker_role") or "unknown"
        for segment in selected
    }

    confidences: list[float] = []
    for segment in selected:
        try:
            confidence: float = float(segment.get("confidence"))
        except (TypeError, ValueError, OverflowError):
            continue

        if math.isfinite(confidence):
            confidences.append(confidence)

    start: float = min(segment["start"] for segment in selected)
    end: float = max(segment["end"] for segment in selected)

    try:
        seek: float | None = float(selected[0].get("recording_start_seconds"))
    except (TypeError, ValueError, OverflowError):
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


def _review_result(
    item: dict,
    message: str,
    error_code: str,
    evidence_type: str = "INVALID",
) -> tuple[dict, str]:
    """Return a consistent unresolved decision without verified evidence."""
    result: dict = {
        **item,
        "status": "review_required",
        "result": "REVIEW_REQUIRED",
        "evidence": [],
        "evidence_type": evidence_type,
        "evidence_verified": False,
        "evidence_validation_reason": message,
    }
    return result, error_code


def validate_criterion_evidence(
    item: dict,
    segments: list[dict],
    duration: object = None,
) -> tuple[dict, str | None]:
    """Verify quoted text, not the semantic correctness of a grading decision."""
    status: str = str(
        item.get("status") or item.get("result") or "review_required"
    ).strip().lower().replace(" ", "_")
    allowed_statuses: set[str] = {
        "pass", "partial", "fail", "not_applicable", "review_required",
    }
    if status not in allowed_statuses:
        return _review_result(
            item, f"Unsupported criterion status: {status}", "invalid_status",
        )

    reason: str = str(
        item.get("rationale") or item.get("reason") or ""
    ).strip()
    if status == "not_applicable" and not reason:
        return _review_result(
            item,
            "A not-applicable decision requires a rationale "
            "explaining why the criterion does not apply.",
            "missing_applicability_reason",
        )

    raw_evidence: Any = item.get("evidence")
    excerpts: list[str] = []
    if raw_evidence is None:
        pass
    elif isinstance(raw_evidence, str):
        if raw_evidence.strip():
            excerpts.append(raw_evidence.strip())
    elif isinstance(raw_evidence, list):
        for raw_entry in raw_evidence:
            if not isinstance(raw_entry, dict):
                return _review_result(
                    item, "Each evidence entry must be an excerpt object.",
                    "invalid_evidence_format",
                )
            quote: Any = raw_entry.get("excerpt")
            if not isinstance(quote, str) or not quote.strip():
                return _review_result(
                    item, "Each evidence entry requires a nonempty string excerpt.",
                    "invalid_evidence_format",
                )
            excerpts.append(quote.strip())
    else:
        return _review_result(
            item, "Evidence must be a string or an array of excerpt objects.",
            "invalid_evidence_format",
        )

    evidence: list[dict] = []
    for quote in excerpts:
        located: list[dict] = locate_excerpt(quote, segments, duration)
        if not located:
            return _review_result(
                item,
                "Evidence excerpt could not be uniquely validated against "
                "stored timestamped transcript segments.",
                "excerpt_mismatch",
            )
        evidence.extend(located)

    if status in {"pass", "partial"} and not evidence:
        return _review_result(
            item,
            "A positive criterion result requires validated timestamped evidence.",
            "missing_positive_evidence",
        )

    if status == "fail" and not evidence:
        omission_item: dict = {
            **item,
            "reason": reason,
            "rationale": reason or "No supporting evidence was supplied.",
        }
        return _review_result(
            omission_item,
            "An omission failure requires a separate check of "
            "criterion applicability and recording completeness.",
            "unverified_omission",
            evidence_type="ABSENCE",
        )

    result: dict = {
        **item,
        "status": status,
        "result": status.upper(),
        "evidence": evidence,
        "evidence_type": "PRESENT" if evidence else "NONE",
        "evidence_verified": bool(evidence),
        "reason": reason,
    }
    # Clear stale validation errors if this item was successfully revalidated.
    result.pop("evidence_validation_reason", None)
    return result, None


def validate_criteria(
    criteria: Iterable[dict],
    segments: list[dict],
    duration: object = None,
) -> tuple[list[dict], list[str]]:
    """Validate each criterion and collect actionable error codes."""
    validated: list[dict] = []
    errors: list[str] = []
    for item in criteria or []:
        if not isinstance(item, dict):
            errors.append("unknown:invalid_criterion_format")
            continue
        value: dict
        error: str | None
        value, error = validate_criterion_evidence(item, segments, duration)
        validated.append(value)
        if error:
            identifier: str = str(
                item.get("criterion_id") or item.get("key") or "unknown"
            )
            errors.append(f"{identifier}:{error}")
    return validated, errors
