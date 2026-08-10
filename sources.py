"""""
Purpose:
abstract/interface class for retrieving Ytel call data
"""

from abc import ABC, abstractmethod

#an abstract class for recording and metadata, this is supposed
#to be implemented into the YtelSource class
class RecordingSource(ABC):
    """common interface for anything that supplies the recording to the QA pipeline"""

    # abstract method for recording downloads
    @abstractmethod
    def download(self) -> str:
        """Return the local path to the downloaded recording"""
        raise NotImplementedError

    # abstract method for meta data
    @abstractmethod
    def metadata(self, call: dict) -> dict:
        """Return metadata in the format expected by process_call()"""
        raise NotImplementedError

