"""Auditable source-dialer-first calibration selection."""
from __future__ import annotations
import json
import logging

from config import CALIBRATION_ROUTES
from program_classifier import classify_program


VALID_CALIBRATIONS = {"DEBT", "VA", "MAGNOLIA"}
log = logging.getLogger(__name__)


def _text(value) -> str:
    return str(value or "").strip()


def source_dialer(metadata: dict) -> str:
    return _text(
        metadata.get("source_dialer")
        or metadata.get("vicidial_system")
        or metadata.get("dialer_source")
        or metadata.get("source")
    ).casefold()


def select_calibration(metadata: dict, transcript: str = "") -> dict:
    """Select a calibration with exact routes before safe legacy detection."""
    metadata = metadata or {}
    dialer = source_dialer(metadata)
    campaign = _text(metadata.get("campaign_id") or metadata.get("campaign"))
    list_id = _text(metadata.get("list_id"))

    for kind, identifier in (("campaign", campaign), ("list", list_id)):
        if not identifier:
            continue
        selected = CALIBRATION_ROUTES.get((dialer, f"{kind}:{identifier}".casefold()))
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

    # Preserve genuine database/filename metadata as the required fallback.
    # Dialer ingestion no longer injects these values, so they now represent
    # independent upstream evidence rather than an implicit source route.
    fallback_metadata = dict(metadata)
    classification = classify_program(transcript, fallback_metadata)
    selected = _text(classification.get("primary_program")).upper()
    if selected in VALID_CALIBRATIONS and classification.get("classification_status") != "manual_review":
        classifier_method = _text(classification.get("classification_method")).casefold()
        method = "CLIENT_MAPPING" if "client" in classifier_method else "FILENAME_HINT"
        return _result(dialer, campaign, list_id, selected,
                       method,
                       "No configured dialer route matched; existing metadata/filename detection selected the calibration")

    reason = (
        f"No valid calibration route for source_dialer={dialer or 'missing'}, "
        f"campaign_id={campaign or 'missing'}, list_id={list_id or 'missing'}"
    )
    return _result(dialer, campaign, list_id, None, "UNMAPPED", reason)


def _result(dialer, campaign, list_id, selected, method, reason):
    log.info("calibration_route %s", json.dumps({
        "dialer": dialer or None, "campaign": campaign or None,
        "selected_program": selected, "routing_method": method,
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
    }
