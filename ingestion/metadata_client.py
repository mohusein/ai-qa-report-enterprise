"""Interface for enriching SFTP filenames with custom-system API metadata."""
from __future__ import annotations

from typing import Protocol


class MetadataClient(Protocol):
    def lookup(self, *, source_call_id: str | None, record_id: str | None) -> dict:
        """Return sanitized call metadata from the custom system."""


class NullMetadataClient:
    """Used until the custom-system API response and authentication are known."""

    def lookup(self, *, source_call_id: str | None, record_id: str | None) -> dict:
        return {}
