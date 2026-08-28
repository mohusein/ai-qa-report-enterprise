"""Central VICIdial disposition normalization and grading eligibility rules."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CanonicalDisposition:
    raw_code: str | None
    canonical_code: str
    description: str
    resolution_status: str
    qa_eligible: bool


_CANONICAL = {
    "FAX": ("Fax", False),
    "DNC": ("Do Not Call", False),
    "NO_HOME_LOAN": ("No Home Loan", False),
    "TRANSFERRED": ("Successful Transfer", True),
    "TRANSFER_NO_PICKUP": ("Transfer — No Pickup", False),
    "HANGUP_ON_TRANSFER": ("Hang Up During Transfer", False),
    "LANGUAGE_BARRIER": ("Language Barrier", False),
    "UNMATCHED_LEAD": ("Unmatched Lead", False),
    "WRONG_INFORMATION": ("Wrong Information", False),
    "DUPLICATE_LEAD": ("Duplicate Lead", False),
    "NO_DEBT": ("No Debt", False),
    "NO_INCOME": ("No Income", False),
    "UNQUALIFIED_SELLING_HOME": ("Unqualified — Selling Home", False),
}

_COMMON_ALIASES = {
    "FM": "FAX", "AFAX": "FAX",
    "NDNC": "DNC", "DNC": "DNC",
    "NHL": "NO_HOME_LOAN", "NL": "NO_HOME_LOAN",
    "XFER": "TRANSFERRED", "XFERNA": "TRANSFER_NO_PICKUP",
    "HH": "HANGUP_ON_TRANSFER", "LB": "LANGUAGE_BARRIER",
    "UM": "UNMATCHED_LEAD", "WRI": "WRONG_INFORMATION",
    "DL": "DUPLICATE_LEAD", "ND": "NO_DEBT", "NOI": "NO_INCOME",
    "UQSH": "UNQUALIFIED_SELLING_HOME",
}

# Dialer overrides live here rather than in ingestion or UI conditionals.
_DIALER_ALIASES = {
    "vicidial_red": {},
    "vicidial_green": {},
    "vicidial_blue": {"WI": "WRONG_INFORMATION"},
}


def normalize_disposition(raw_code, source_dialer: str | None = None) -> CanonicalDisposition:
    raw = str(raw_code).strip().upper() if raw_code not in (None, "") else None
    if raw is None:
        return CanonicalDisposition(None, "DISPOSITION_UNRESOLVED", "Disposition Unresolved", "UNRESOLVED", False)
    dialer = str(source_dialer or "").strip().casefold()
    canonical = _DIALER_ALIASES.get(dialer, {}).get(raw, _COMMON_ALIASES.get(raw))
    if canonical is None:
        return CanonicalDisposition(raw, raw, f"Unmapped disposition ({raw})", "UNMAPPED", False)
    description, eligible = _CANONICAL[canonical]
    return CanonicalDisposition(raw, canonical, description, "RESOLVED", eligible)


def disposition_mapping(source_dialer: str | None = None) -> dict[str, str]:
    dialer = str(source_dialer or "").strip().casefold()
    return {**_COMMON_ALIASES, **_DIALER_ALIASES.get(dialer, {})}
