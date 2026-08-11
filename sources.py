"""""
Purpose:
abstract/interface class for retrieving Ytel call data
"""

from abc import ABC, abstractmethod

#an abstract class for recording and metadata, this is supposed
#to be implemented into the YtelSource class
class RecordingSource(ABC):
    """common interface for anything that supplies the recording to the QA pipeline"""

    @abstractmethod
    def get_calls(self) -> list[dict]:
        """Return available calls from the source"""
        raise NotImplementedError

    @abstractmethod
    def get_call(self) -> dict | None:
        """Return one call by ID or none if it does not exist"""
        raise NotImplementedError

    @abstractmethod
    def get_recording(self, call: dict):
        """Return the recording associated with a call"""
        raise NotImplementedError

    @abstractmethod
    def download(self) -> str:
        """Return the local path to the downloaded recording"""
        raise NotImplementedError

    @abstractmethod
    def metadata(self, call: dict) -> dict:
        """Return metadata in the format expected by process_call()"""
        raise NotImplementedError

