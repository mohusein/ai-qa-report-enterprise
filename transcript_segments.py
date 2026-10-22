"""Canonical transcript-segment contract and diarization-free role fallback."""
from __future__ import annotations

import re
import math
from typing import Any

AGENT = re.compile(r"\b(?:this is|my name is|magnolia bank|recorded line|call is being recorded|833|callback number|loan balance|home value|credit score|equity disbursement|grab (?:a|the) banker|connect you)\b", re.I)
HOMEOWNER = re.compile(r"\b(?:yes|yeah|no|nope|i don'?t|i have|my (?:balance|home|score|mortgage)|not interested|call me back)\b", re.I)
BANKER = re.compile(r"\b(?:banker|loan officer|mortgage specialist|how can i help|go over (?:the )?(?:numbers|options))\b", re.I)
TRANSFER = re.compile(r"\b(?:banker|specialist|connect|transfer|bringing .* on)\b", re.I)


def _number(value, default=0.0) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def canonicalize_segments(raw_segments: Any) -> list[dict]:
    """Normalize segment fields without inventing timestamps or identities."""
    items: list[dict] = []

    if not isinstance(raw_segments, (list, tuple)):
        return items

    for raw in raw_segments:
        if isinstance(raw, dict):
            text: str = str(
                raw.get("text")
                or raw.get("content")
                or raw.get("utterance")
                or ""
            ).strip()

            if text:
                raw_start: Any = raw.get("start_seconds")
                if raw_start is None:
                    raw_start = raw.get("start")

                raw_end: Any = raw.get("end_seconds")
                if raw_end is None:
                    raw_end = raw.get("end")

                start: float | None = None
                end: float | None = None

                if (
                    not isinstance(raw_start, bool)
                    and not isinstance(raw_end, bool)
                ):
                    try:
                        start = float(raw_start)
                        end = float(raw_end)
                    except (TypeError, ValueError, OverflowError):
                        start = None
                        end = None

                is_valid_segment: bool = (
                    start is not None
                    and end is not None
                    and math.isfinite(start)
                    and math.isfinite(end)
                    and start >= 0
                    and end > start
                )

                if is_valid_segment:
                    speaker_id: Any = raw.get("speaker_id")

                    if speaker_id is None or speaker_id == "":
                        speaker_id = raw.get("speaker")

                    technical: str = (
                        str(speaker_id).strip()
                        if speaker_id is not None
                        else ""
                    )

                    if technical.casefold() in {
                        "unknown",
                        "unknown speaker",
                        "speaker_unknown",
                        "none",
                        "null",
                    }:
                        technical = ""

                    role: str = str(
                        raw.get("speaker_role") or "unknown"
                    ).strip().casefold()
                    role = {'customer': 'homeowner', 'client': 'homeowner', 'operator': 'agent'}.get(role, role)

                    if role not in {
                        "agent", "homeowner", "banker", "unknown"
                    }:
                        role = "unknown"

                    items.append({
                        **({"speaker_role_reviewed": raw.get("speaker_role_reviewed") is True}
                           if "speaker_role_reviewed" in raw else {}),
                        "speaker_id": technical,
                        "speaker_role": role,
                        "speaker_label": str(
                            raw.get("speaker_label") or ""
                        ).strip(),
                        "text": text,
                        "start_seconds": start,
                        "end_seconds": end,
                        "confidence": raw.get("confidence"),
                        **({"contextual_role": {**raw["contextual_role"], "grading_authorized": False}}
                           if isinstance(raw.get("contextual_role"), dict) and raw["contextual_role"] else {}),
                        "words": (
                            raw["words"]
                            if isinstance(raw.get("words"), list)
                            else []
                        ),
                    })

    _resolve_roles(items)
    return items

def _resolve_roles(items: list[dict]) -> None:
    """Preserve supplied identities and roles without guessing from speech."""
    labels = {
        "agent": "Agent",
        "homeowner": "Customer",
        "banker": "Banker",
        "unknown": "Unknown speaker",
    }

    for item in items:
        speaker_id = item.get("speaker_id")
        role = str(
            item.get("speaker_role") or "unknown"
        ).strip().casefold()

        if role not in labels:
            role = "unknown"

        item["speaker_role"] = role

        # Keep real speaker IDs; don't manufacture identities.
        item["speaker_id"] = speaker_id or ""

        # Preserve supplied labels, otherwise use known role or ID.
        label = str(item.get("speaker_label") or "").strip()

        if label.casefold() in {"unknown", "unknown speaker", "speaker_unknown", "unresolved"}:
            label = ""
        if role != 'unknown':
            label = labels[role]
        if not label:
            if role != "unknown":
                label = labels[role]
            elif speaker_id:
                match = re.fullmatch(r"SPEAKER_(\d+)", str(speaker_id), re.I)
                label = f"Speaker {int(match.group(1)) + 1}" if match else f"Speaker {speaker_id}"
            else:
                label = labels["unknown"]

        item["speaker_label"] = label
