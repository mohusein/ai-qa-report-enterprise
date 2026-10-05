"""Auditable source-dialer-first calibration selection."""
from __future__ import annotations
import json
import logging
import hashlib

from config import CALIBRATION_ROUTES
from program_classifier import classify_program


VALID_CALIBRATIONS = {"DEBT", "IDRDEBT", "VA", "MAGNOLIA"}
PROGRAMS = ("DEBT", "IDRDEBT", "VA", "MAGNOLIA")
CLIENT_BY_CALIBRATION = {
    "DEBT": "Consumer Relief Group",
    "IDRDEBT": "Iconic Debt Relief",
    "VA": "US Home Advisors",
    "MAGNOLIA": "Magnolia Bank",
}

log = logging.getLogger(__name__)


def _text(value) -> str:
    return str(value or "").strip()


def _identifier(value) -> str:
    """Normalize route identifiers without destroying meaningful leading zeroes."""
    return " ".join(_text(value).split()).casefold()


def canonical_source(value) -> str:
    """Normalize configured source names and the historic color aliases."""
    value = _identifier(value).replace("-", "_").replace(" ", "_")
    aliases = {
        "red": "vicidial_red", "vicidial_red": "vicidial_red",
        "green": "vicidial_green", "vicidial_green": "vicidial_green",
        "blue": "vicidial_blue", "vicidial_blue": "vicidial_blue",
    }
    if value in aliases:
        return aliases[value]
    for color in ("red", "green", "blue"):
        if value.endswith(f"_{color}"):
            return f"vicidial_{color}"
    return value


def source_dialer(metadata: dict) -> str:
    return canonical_source(
        metadata.get("source_dialer")
        or metadata.get("vicidial_system")
        or metadata.get("dialer_source")
        or metadata.get("source")
    ).casefold()


def select_calibration(metadata: dict, transcript: str = "") -> dict:
    """Select a calibration with exact routes before safe legacy detection."""
    metadata = metadata or {}
    dialer = source_dialer(metadata)
    campaign = _identifier(metadata.get("campaign_id") or metadata.get("campaign"))
    list_id = _identifier(metadata.get("list_id"))

    for kind, identifier in (("campaign", campaign), ("list", list_id)):
        if not identifier:
            continue
        selected = CALIBRATION_ROUTES.get((dialer, f"{kind}:{identifier}"))
        if selected is None:
            selected = CALIBRATION_ROUTES.get((dialer, identifier.casefold()))
        if selected is not None:
            selected = _text(selected).upper()
            if selected not in VALID_CALIBRATIONS:
                return _result(dialer, campaign, list_id, None, "UNMAPPED",
                               f"Invalid calibration {selected!r} in exact {kind} route")
            return _result(dialer, campaign, list_id, selected,
                           "DIALER_CAMPAIGN" if kind == "campaign" else "DIALER_LIST",
                           f"Selected {selected} because source {dialer} and {kind}_id {identifier} matched an explicit routing rule.")

    # Authoritative VICIdial enrichment is considered before any filename hint.
    authoritative = {
        key: metadata.get(key) for key in (
            "database_program", "source_program", "campaign_name", "client",
            "client_name", "primary_client_name", "src", "script_src",
            "script_type", "source_id", "vendor_lead_code",
        ) if metadata.get(key) not in (None, "")
    }
    classification = classify_program("", authoritative)
    selected = _text(classification.get("primary_program")).upper()
    if selected in VALID_CALIBRATIONS and classification.get("classification_status") != "manual_review":
        return _result(dialer, campaign, list_id, selected,
                       "VICIDIAL_METADATA",
                       "No explicit campaign/list route matched; authoritative VICIdial metadata selected the calibration")

    filename_hint = metadata.get("filename_loan_hint")
    if metadata.get("loan_hint_reliable") is True and filename_hint in (None, ""):
        filename_hint = metadata.get("loan_hint")
    classification = classify_program("", {
        "filename_loan_hint": filename_hint,
        "loan_hint_reliable": filename_hint not in (None, ""),
    })
    selected = _text(classification.get("primary_program")).upper()
    if selected in VALID_CALIBRATIONS and classification.get("classification_status") != "manual_review":
        return _result(dialer, campaign, list_id, selected, "FILENAME_HINT",
                       "No verified source route matched; normalized filename hint selected the calibration")

    verified_metadata = bool(campaign or list_id or authoritative or metadata.get("metadata_sync_complete"))
    reason = (
        f"No valid calibration route for source_dialer={dialer or 'missing'}, "
        f"campaign_id={campaign or 'missing'}, list_id={list_id or 'missing'}"
    )
    method = "UNMAPPED" if verified_metadata else "PENDING_METADATA"
    status = "unknown_script" if verified_metadata else "pending_script_resolution"
    return _result(dialer, campaign, list_id, None, method, reason, status=status)


def _result(dialer, campaign, list_id, selected, method, reason, status=None):
    status = status or "resolved"
    log.info("calibration_route %s", json.dumps({
        "dialer": dialer or None, "campaign": campaign or None,
        "selected_program": selected, "routing_method": method,
        "script_resolution_status": status,
        "rubric_version": "magnolia-green-2026.08-v3" if selected == "MAGNOLIA" else None,
    }))
    return {
        "source_dialer": dialer or None,
        "campaign_id": campaign or None,
        "list_id": list_id or None,
        "selected_calibration": selected,
        "calibration_key": selected,
        "calibration_selection_method": method,
        "calibration_routing_error": None if selected else reason,
        "calibration_selection_reason": reason,
        "script_resolution_status": status,
        "resolved_client": CLIENT_BY_CALIBRATION.get(selected),
    }


def log_resolution(metadata: dict, result: dict) -> None:
    """Emit routing facts without customer data or raw recording identifiers."""
    raw_id = _text(metadata.get("recording_id") or metadata.get("record_id"))
    redacted = hashlib.sha256(raw_id.encode()).hexdigest()[:10] if raw_id else None
    log.info("script_resolution %s", json.dumps({
        "recording_id": redacted,
        "source": result.get("source_dialer"),
        "campaign_id": result.get("campaign_id"),
        "list_id": result.get("list_id"),
        "resolution_method": result.get("calibration_selection_method"),
        "resolved_script": result.get("selected_calibration"),
        "unresolved_reason": result.get("calibration_routing_error"),
    }))
