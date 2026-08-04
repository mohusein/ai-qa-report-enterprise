"""
file_parser.py — Extract metadata from audio/transcript filenames.

Supports multiple filename formats:

  Multipart format:
    2245233272-twagner 1 of 6 (4).mp3
    └─ call ID: 2245233272  agent: twagner  segment: 1 of 6

  Dialer format:
    20260615-120636_2012298_7576049254_VA_V6151206220002012298_tpenninger-all.mp3
    └─ date: 20260615  agent: tpenninger  phone: 7576049254

  HTTP archive format:
    20260625-145132_3183298916-all.mp3
    └─ date: 20260625  phone: 3183298916

  Transcript format:
    John_Doe-5551234567-2026-05-28.txt
    └─ agent: John Doe  phone: 5551234567  date: 2026-05-28
"""

import re
from datetime import datetime
from pathlib import Path


def normalize_loan_hint(value: str | None) -> str | None:
    """Map filename/dialer codes to the loan types used by the QA engine."""
    if not value:
        return None

    value = value.strip().lower()

    if value in {"va", "veteran", "veterans"}:
        return "VA"

    if value in {"debt", "dt", "d", "credit", "cc"}:
        return "Debt"

    if value in {"idr", "iconic"}:
        return "IDR"

    if value in {"magnolia", "maggnolia", "mag"}:
        return "Magnolia"

    if value in {
        "mortgage",
        "mtg",
        "mort",
        "home",
        "fha",
        "refi",
        "refinance",
    }:
        return "Mortgage"

    return None


def parse_filename(filename: str) -> dict:
    """
    Extract call metadata from a recording or transcript filename.

    Multipart recordings receive:

    - A unique source_call_id for each segment.
    - A shared parent_call_id for grouping the complete call.
    - A segment number used to put the recordings in order.
    """
    stem = Path(filename).stem

    # ---------------------------------------------------------
    # Format 1: Multipart call
    # ---------------------------------------------------------
    # 2245233272-twagner 1 of 6 (4)
    #
    # 2245233272 = shared parent call ID
    # twagner = agent username
    # 1 = current recording segment
    # 6 = total recording segments
    # (4) = duplicate-download suffix; ignored

    multipart_match = re.fullmatch(
        r"(?P<parent_call_id>\d+)"
        r"-(?P<agent_username>.+?)\s+"
        r"(?P<segment_number>\d+)\s+of\s+"
        r"(?P<total_segments>\d+)"
        r"(?:\s+\(\d+\))?",
        stem,
        re.IGNORECASE,
    )

    if multipart_match:
        parent_call_id = multipart_match.group("parent_call_id")
        agent_username = multipart_match.group("agent_username").strip()
        segment_number = int(
            multipart_match.group("segment_number")
        )
        total_segments = int(
            multipart_match.group("total_segments")
        )

        segment_id = (
            f"{parent_call_id}-"
            f"{segment_number}-of-{total_segments}"
        )

        return {
            "agent_name": None,
            "agent_username": agent_username,
            "loan_hint": None,
            "lead_phone": None,
            "call_date": None,
            "call_started_at": None,

            # Unique identifiers for this specific recording segment
            "record_id": segment_id,
            "source_call_id": segment_id,

            # Shared identifier for all recordings in the call
            "parent_call_id": parent_call_id,

            # Segment ordering information
            "segment_number": segment_number,
            "total_segments": total_segments,
            "recording_scope": "multipart",
        }

    # ---------------------------------------------------------
    # Format 2: Dialer export
    # ---------------------------------------------------------
    # 20260615-120636_2012298_7576049254_VA_
    # V6151206220002012298_tpenninger-all

    dialer_match = re.fullmatch(
        r"(?P<date>\d{8})-(?P<time>\d{6})"
        r"_(?P<record_id>\d+)"
        r"_(?P<phone>\d{7,15})"
        r"_(?P<loan_code>[A-Za-z]+)"
        r"_(?P<source_call_id>[^_]+)"
        r"_(?P<agent_username>[A-Za-z0-9.]+)"
        r"(?:-(?P<recording_scope>[A-Za-z0-9]+))?",
        stem,
    )

    if dialer_match:
        try:
            call_started_at = datetime.strptime(
                (
                    f"{dialer_match.group('date')}"
                    f"{dialer_match.group('time')}"
                ),
                "%Y%m%d%H%M%S",
            )

            call_date = call_started_at.strftime("%Y-%m-%d")

        except ValueError:
            call_started_at = None
            call_date = None

        return {
            "agent_name": None,
            "agent_username": dialer_match.group(
                "agent_username"
            ),
            "loan_hint": normalize_loan_hint(
                dialer_match.group("loan_code")
            ),
            "lead_phone": dialer_match.group("phone"),
            "call_date": call_date,
            "call_started_at": (
                call_started_at.isoformat()
                if call_started_at
                else None
            ),
            "record_id": dialer_match.group("record_id"),
            "source_call_id": dialer_match.group(
                "source_call_id"
            ),
            "parent_call_id": dialer_match.group(
                "source_call_id"
            ),
            "segment_number": None,
            "total_segments": None,
            "recording_scope": dialer_match.group(
                "recording_scope"
            ),
        }

    # ---------------------------------------------------------
    # Format 3: HTTP archive
    # ---------------------------------------------------------
    # 20260625-145132_3183298916-all

    archive_match = re.fullmatch(
        r"(?P<date>\d{8})-(?P<time>\d{6})"
        r"_(?P<phone>\d{7,15})"
        r"(?:-(?P<recording_scope>[A-Za-z0-9]+))?",
        stem,
    )

    if archive_match:
        try:
            call_started_at = datetime.strptime(
                (
                    f"{archive_match.group('date')}"
                    f"{archive_match.group('time')}"
                ),
                "%Y%m%d%H%M%S",
            )

        except ValueError:
            call_started_at = None

        return {
            "agent_name": None,
            "agent_username": None,
            "loan_hint": None,
            "lead_phone": archive_match.group("phone"),
            "call_date": (
                call_started_at.strftime("%Y-%m-%d")
                if call_started_at
                else None
            ),
            "call_started_at": (
                call_started_at.isoformat()
                if call_started_at
                else None
            ),
            "record_id": None,
            "source_call_id": stem,
            "parent_call_id": stem,
            "segment_number": None,
            "total_segments": None,
            "recording_scope": archive_match.group(
                "recording_scope"
            ),
        }

    # ---------------------------------------------------------
    # Format 4: Transcript export
    # ---------------------------------------------------------
    # John_Doe-5551234567-2026-05-28

    parts = stem.split("-")

    if len(parts) >= 5:
        return {
            "agent_name": parts[0].replace("_", " "),
            "agent_username": None,
            "loan_hint": None,
            "lead_phone": parts[1],
            "call_date": "-".join(parts[2:5]),
            "call_started_at": None,
            "record_id": None,
            "source_call_id": None,
            "parent_call_id": None,
            "segment_number": None,
            "total_segments": None,
            "recording_scope": None,
        }

    # ---------------------------------------------------------
    # Fallback
    # ---------------------------------------------------------

    return {
        "agent_name": None,
        "agent_username": None,
        "loan_hint": None,
        "lead_phone": None,
        "call_date": None,
        "call_started_at": None,
        "record_id": None,
        "source_call_id": None,
        "parent_call_id": None,
        "segment_number": None,
        "total_segments": None,
        "recording_scope": None,
    }