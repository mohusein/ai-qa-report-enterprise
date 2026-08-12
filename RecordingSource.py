"""
Interface for sources that provide calls and recordings
This is to pull calls from all three databases

"""
from abc import ABC, abstractmethod


class RecordingSource(ABC):

    @abstractmethod
    def get_calls(self) -> list[dict]:
        """Return all available calls."""
        raise NotImplementedError

    @abstractmethod
    def get_call(self, call_id: str) -> dict | None:
        """Return one call by ID, or None if it doesn't exist."""
        raise NotImplementedError

    @abstractmethod
    def get_recording(self, call: dict):
        """Return the recording associated with a call."""
        raise NotImplementedError

    @abstractmethod
    def download(self, recording) -> str:
        """Download a recording and return its local path."""
        raise NotImplementedError

    @abstractmethod
    def metadata(self, call: dict) -> dict:
        """Return metadata for the QA pipeline."""
        raise NotImplementedError