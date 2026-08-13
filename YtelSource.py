"""
purpose:
concrete class for Ytel source recordings,
uses implemented methods from sources.py, an
interface for Ytel
"""
from sources import RecordingSource


class YtelSource(RecordingSource):
    """Source implementation for Ytel recordings."""

    #constructor
    def __init__(self, calldata: list[dict], username: str, password: str):
        self._calldata = calldata
        self._username = username
        self._password = password
        self._access_token: str | None = None

    def authenticate(self) -> None:
        raise NotImplementedError

    #get one call
    def get_call(self, call_id: str) -> dict | None:
        for call in self._calldata:
            if call.get("call_id") == call_id:
                return call

        return None

    #accessors
    def get_calls(self) -> list[dict]:
        """return all available calls"""
        return self._calldata

    def get_username(self) -> str:
        """Return the Ytel username."""
        return self._username

    def get_password(self) -> str:
        """Return the Ytel password."""
        return self._password

    def get_access_token(self) -> str | None:
        """Return the current Ytel access token."""
        return self._access_token

    def get_recording(self, call: dict):
        raise NotImplementedError

    #download the calls from the Ytel api
    def download(self, recording) -> str:
        """Return the local path to the downloaded recording."""
        raise NotImplementedError

    # get the metadata for calls
    def metadata(self, call: dict) -> dict:
        """Return metadata in the format expected by process_call()."""
        return{
            "uuid": call.get("call_id"),
            "agent_name": call.get("agent_name"),
            "lead_phone": call.get("lead_phone"),
            "call_date": call.get("call_date"),
        }