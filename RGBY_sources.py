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
        _sftp_server: str,
        _sftp_port: int = 3306,
        _sftp_name: str | None = None,
        _sftp_user: str | None = None,
        _sftp_password: str | None = None,

    ):
        self._sftp_server = _sftp_server
        self._sftp_port = _sftp_port
        self._sftp_name = _sftp_name
        self._sftp_user = _sftp_user
        self._sftp_password = _sftp_password

    #accessors
    def get_host(self) -> str:
        return self._sftp_server

    def get_sftp_port(self) -> int:
        return self._sftp_port

    def get_user(self) -> str | None:
        return self._sftp_user

    def get_name(self) -> str | None:
        return self._sftp_name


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