"""Dynamic client resolution from dialer metadata.

Client identity is derived from database/metadata fields in priority order:
  1. Explicit ``client`` or ``client_name`` key already set upstream
  2. ``src`` / ``script_src`` field (SRC=DEBT → Consumer Relief Group, etc.)
  3. ``type`` / ``script_type`` field (TYPE=29 → Consumer Relief Group)
  4. ``campaign_id`` / ``campaign`` pattern match
  5. ``source_program`` / ``program`` field
  6. Transcript vocabulary fallback (lowest priority, for legacy support)

When no mapping is found the call is labelled ``Unmapped Client`` and flagged
for manual review rather than silently assigned a guessed client.

Calibration → client mapping
─────────────────────────────
  DEBT  (SRC=DEBT, TYPE=29)   → Consumer Relief Group
  VA    (campaign VA/*)       → US Home Advisors
  MAGNOLIA (SRC=Magnolia, TYPE=37) → Magnolia Bank

These mappings are intentionally code-only and do not require a database table
because the source identifiers are stable.  A future database-driven mapping
can replace or augment this module without changing callers.
"""
from __future__ import annotations

import re


# ---------------------------------------------------------------------------
# Explicit source-identifier → client tables
# ---------------------------------------------------------------------------

_SRC_TO_CLIENT: dict[str, str] = {
    "debt": "Consumer Relief Group",
    "magnolia": "Magnolia Bank",
    "va": "US Home Advisors",
}

_TYPE_TO_CLIENT: dict[str, str] = {
    "29": "Consumer Relief Group",       # DEBT type 29
    "37": "Magnolia Bank",               # Magnolia type 37
}

_CAMPAIGN_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^debt\b", re.I), "Consumer Relief Group"),
    (re.compile(r"^va\b", re.I), "US Home Advisors"),
    (re.compile(r"^mor\b|^mortgage\b", re.I), "Magnolia Bank"),
    (re.compile(r"^mag\b|^magnolia\b", re.I), "Magnolia Bank"),
    (re.compile(r"consumer.?relief", re.I), "Consumer Relief Group"),
    (re.compile(r"us.?home.?advisors", re.I), "US Home Advisors"),
    (re.compile(r"magnolia.?bank", re.I), "Magnolia Bank"),
]

_TRANSCRIPT_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bconsumer relief group\b", re.I), "Consumer Relief Group"),
    (re.compile(r"\bus home advisors\b", re.I), "US Home Advisors"),
    (re.compile(r"\bmagnolia bank\b", re.I), "Magnolia Bank"),
]

UNMAPPED = "Unmapped Client"
CALIBRATION_CLIENTS = {
    "DEBT": "Consumer Relief Group",
    "VA": "US Home Advisors",
    "MAGNOLIA": "Magnolia Bank",
}


def resolve_client(metadata: dict, transcript: str = "") -> tuple[str, str]:
    """Return ``(client_name, resolution_method)`` from metadata or transcript.

    Parameters
    ----------
    metadata:
        The ``metadata_json`` dict stored on the ``IngestedRecordings`` row.
    transcript:
        Optional transcript text.  Used only as a last resort.

    Returns
    -------
    (client_name, method)
        ``method`` is one of: ``explicit``, ``src``, ``type``, ``campaign``,
        ``source_program``, ``transcript``, or ``unmapped``.
    """
    selected = str(metadata.get("selected_calibration") or metadata.get("calibration_key") or "").strip().upper()
    if selected in CALIBRATION_CLIENTS:
        return CALIBRATION_CLIENTS[selected], "selected_calibration"

    # 1. Explicit client key already set (e.g. by a previous enrichment step)
    for key in ("client", "client_name"):
        value = str(metadata.get(key) or "").strip()
        if value and value != UNMAPPED:
            return value, "explicit"

    # 2. src / script_src field
    for key in ("src", "script_src", "script_source"):
        value = str(metadata.get(key) or "").strip().casefold()
        if value in _SRC_TO_CLIENT:
            return _SRC_TO_CLIENT[value], "src"

    # 3. type / script_type field
    for key in ("type", "script_type"):
        value = str(metadata.get(key) or "").strip()
        if value in _TYPE_TO_CLIENT:
            return _TYPE_TO_CLIENT[value], "type"

    # 4. campaign_id / campaign
    for key in ("campaign_id", "campaign"):
        value = str(metadata.get(key) or "").strip()
        if not value:
            continue
        for pattern, client in _CAMPAIGN_PATTERNS:
            if pattern.search(value):
                return client, "campaign"

    # 5. source_program / program / database_program
    for key in ("source_program", "database_program", "program"):
        value = str(metadata.get(key) or "").strip().casefold()
        if value in _SRC_TO_CLIENT:
            return _SRC_TO_CLIENT[value], "source_program"
        for key2, client in _SRC_TO_CLIENT.items():
            if len(key2) >= 4 and key2 in value:
                return client, "source_program"

    # 6. Transcript vocabulary (lowest confidence)
    if transcript:
        for pattern, client in _TRANSCRIPT_PATTERNS:
            if pattern.search(transcript):
                return client, "transcript"

    return UNMAPPED, "unmapped"
