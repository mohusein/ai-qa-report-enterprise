"""
Concrete calls for the red, green, and blue
database. This is class suppose to pull recordings
from all three databases. Data is coming in from
the RecordingSource interface

"""


from sources import RecordingSource


class RGBY_sources(RecordingSource):

    def __init__(
        self,
        _db_host: str,
        _db_port: int = 3306,
        _db_name: str | None = None,
        _db_user: str | None = None,
        _db_password: str | None = None,

    ):
        self._db_host = _db_host
        self._db_port = _db_port
        self._db_name = _db_name
        self._db_user = _db_user
        self._db_password = _db_password

    #accessors
    def get_host(self) -> str:
        return self._db_host

    def get_db_port(self) -> int:
        return self._db_port

    def get_user(self) -> str | None:
        return self._db_user

    def get_name(self) -> str | None:
        return self._db_name


    #implemented methods
    def get_calls(self) -> list[dict]:
        raise NotImplementedError

    def get_call(self, call_id: str) -> dict | None:
        raise NotImplementedError

    def get_recording(self, call: dict):
        raise NotImplementedError

    def download(self, recording) -> str:
        raise NotImplementedError

    def metadata(self, call: dict) -> dict:
        raise NotImplementedError