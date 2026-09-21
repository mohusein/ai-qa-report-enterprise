"""Auditable source-dialer-first calibration selection."""
from __future__ import annotations

from config import CALIBRATION_ROUTES, DIALER_CALIBRATION_MAP
from program_classifier import classify_program


VALID_CALIBRATIONS = {"DEBT", "VA", "MAGNOLIA"}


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
                return _result(dialer, campaign, list_id, None, "routing_error",
                               f"Invalid calibration {selected!r} in exact {kind} route")
            return _result(dialer, campaign, list_id, selected,
                           f"source_dialer_plus_{kind}",
                           f"Exact route matched {dialer} + {kind}_id={identifier}")
        ## Checks for exact routes (either campaign or list-specific routes)
        ## a CALIBRATION_ROUTES key, str tuple, defined in config.py, stores the metadata as a JSON
        ## starts iterating over kind and then identifier, e.g. kind="campaign", identifier="123"
            #   Step 1: check if the identifier is false: since any non-empty string is considered a truth-value, this is NOT satisfied for any non-empty string. When an empty string does pass, it will simply continue to te next iteration.
            #   Step 2: set the value of "selected" as metadata that exists in CALIBRATION_ROUTES
            #   Step 3: check if the assigned selected is None. If it is, assign the selected value as the data in the specified CALIBRATION_ROUTES datatable (JSON). This is sort-of a double-check for setting the "selected" value. Might be overkill.
            #   Step 4: check if the assigned selected is not None. If it is not (none), selected becomes uppercase of whatever is selected. 
                #   Step 4.5: if the selected is not in VALID_CALIBRATIONS, i.e. VA, DEBT, or MAGNOLIA, throws "routing error"
            #   Step 5: once checked everything, returns all the metadata

    selected = DIALER_CALIBRATION_MAP.get(dialer)
    if selected is not None:
        selected = _text(selected).upper()
        if selected not in VALID_CALIBRATIONS:
            return _result(dialer, campaign, list_id, None, "routing_error",
                           f"Invalid calibration {selected!r} in source dialer map")
        return _result(dialer, campaign, list_id, selected, "source_dialer",
                       f"Source dialer map matched {dialer}")

    # Preserve genuine database/filename metadata as the required fallback.
    # Dialer ingestion no longer injects these values, so they now represent
    # independent upstream evidence rather than an implicit source route.
    fallback_metadata = dict(metadata)
    classification = classify_program(transcript, fallback_metadata)
    selected = _text(classification.get("primary_program")).upper()
    if selected in VALID_CALIBRATIONS and classification.get("classification_status") != "manual_review":
        method = _text(classification.get("classification_method")) or "metadata_filename_fallback"
        return _result(dialer, campaign, list_id, selected,
                       f"metadata_filename_fallback:{method}",
                       "No configured dialer route matched; existing metadata/filename detection selected the calibration")

    reason = (
        f"No valid calibration route for source_dialer={dialer or 'missing'}, "
        f"campaign_id={campaign or 'missing'}, list_id={list_id or 'missing'}"
    )
    return _result(dialer, campaign, list_id, None, "unmapped_review_required", reason)


def _result(dialer, campaign, list_id, selected, method, reason):
    return {
        "source_dialer": dialer or None,
        "campaign_id": campaign or None,
        "list_id": list_id or None,
        "selected_calibration": selected,
        "calibration_selection_method": method,
        "calibration_routing_error": None if selected else reason,
        "calibration_selection_reason": reason,
    }
