"""
purpose:
concrete class for Ytel source recordings,
uses implemented methods from sources.py
"""
from sources import RecordingSource


class YtelSource(RecordingSource):
    """Common interface for anything that supplies recordings to the QA pipeline."""

    #constructor
    def __init__(self, call_data: list[dict], user_name: str, password: str):
        self._call_data = call_data
        self._user_name = user_name
        self._password = password
        self._access_token = None

    def authenticate(self):
        raise NotImplementedError

    #get one call
    def get_call(self, call_id: str) -> dict | None:
        for call in self._call_data:
            if call.get("call_id") == call_id:
                return call

        return None

    #get call data, multiple
    def get_calls(self) -> list[dict]:
        return self._call_data

    def get_username(self) -> str:
        return self._user_name

    def get_password(self) -> str:
        return self._password

    def get_access_token(self) -> str | None:
        return self._access_token

    def get_recording(self, call):
        raise NotImplementedError

    #download the calls from the Ytel api
    def download(self) -> str:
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