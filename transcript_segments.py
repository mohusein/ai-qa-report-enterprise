"""Canonical transcript-segment contract and diarization-free role fallback."""
from __future__ import annotations

import re

AGENT = re.compile(r"\b(?:this is|my name is|magnolia bank|recorded line|call is being recorded|833|callback number|loan balance|home value|credit score|equity disbursement|grab (?:a|the) banker|connect you)\b", re.I)
HOMEOWNER = re.compile(r"\b(?:yes|yeah|no|nope|i don'?t|i have|my (?:balance|home|score|mortgage)|not interested|call me back)\b", re.I)
BANKER = re.compile(r"\b(?:banker|loan officer|mortgage specialist|how can i help|go over (?:the )?(?:numbers|options))\b", re.I)
TRANSFER = re.compile(r"\b(?:banker|specialist|connect|transfer|bringing .* on)\b", re.I)


def _number(value, default=0.0) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def canonicalize_segments(raw_segments) -> list[dict]:
    """Map legacy segment shapes, discard empty rows, then resolve stable roles."""
    items = []
    for raw in raw_segments or []:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or raw.get("content") or raw.get("utterance") or "").strip()
        if not text:
            continue
        start = _number(raw.get("start_seconds", raw.get("start", 0)))
        end = max(start, _number(raw.get("end_seconds", raw.get("end", start)), start))
        technical = str(raw.get("speaker_id") or raw.get("speaker") or "").strip()
        if not technical or technical.casefold() in {"unknown", "unknown speaker", "none", "null"}:
            technical = ""
        role = str(raw.get("speaker_role") or "").strip().casefold()
        if role not in {"agent", "homeowner", "banker", "unknown"}:
            role = "unknown"
        items.append({
            "speaker_id": technical,
            "speaker_role": role,
            "speaker_label": str(raw.get("speaker_label") or "").strip(),
            "text": text, "start_seconds": start, "end_seconds": end,
            "confidence": raw.get("confidence"),
            "words": raw.get("words") if isinstance(raw.get("words"), list) else [],
        })
    _resolve_roles(items)
    return items


def _resolve_roles(items: list[dict]) -> None:
    transfer_seen = False
    technical_scores: dict[str, dict[str, int]] = {}
    for item in items:
        sid, text = item["speaker_id"], item["text"]
        if sid:
            scores = technical_scores.setdefault(sid, {"agent": 0, "homeowner": 0, "banker": 0})
            scores["agent"] += 2 if AGENT.search(text) else 0
            scores["homeowner"] += 2 if HOMEOWNER.search(text) else 0
            scores["banker"] += 3 if transfer_seen and BANKER.search(text) else 0
        transfer_seen = transfer_seen or bool(TRANSFER.search(text))
    technical_roles = {
        sid: max(scores, key=scores.get) if max(scores.values()) else "unknown"
        for sid, scores in technical_scores.items()
    }
    transfer_seen = False
    previous = "unknown"
    ids = {"agent": "SPEAKER_00", "homeowner": "SPEAKER_01", "banker": "SPEAKER_02", "unknown": "SPEAKER_UNKNOWN"}
    for item in items:
        original_id = item["speaker_id"]
        text = item["text"]
        role = item["speaker_role"]
        if role == "unknown" and item["speaker_id"]:
            role = technical_roles.get(item["speaker_id"], "unknown")
        if role == "unknown":
            if transfer_seen and BANKER.search(text): role = "banker"
            elif AGENT.search(text) or "?" in text: role = "agent"
            elif HOMEOWNER.search(text): role = "homeowner"
            elif previous != "unknown": role = previous
        item["speaker_role"] = role
        item["speaker_id"] = item["speaker_id"] or ids[role]
        item["speaker_label"] = item["speaker_label"] or (
            f"Speaker {original_id}" if role == "unknown" and original_id else {
            "agent": "Agent", "homeowner": "Homeowner", "banker": "Banker", "unknown": "Unknown speaker"
        }[role])
        previous = role
        transfer_seen = transfer_seen or bool(TRANSFER.search(text))
