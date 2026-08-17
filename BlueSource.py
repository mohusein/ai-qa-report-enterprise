"""
concrete class for blue VICIdial server

"""


from RGBY_sources import RGBY_sources
import paramiko
from pathlib import Path

# get the host data from the config file
from config import (
    BLUE_SFTP_SERVER,
    BLUE_SFTP_NAME,
    BLUE_SFTP_PORT,
    BLUE_SFTP_USER,
    BLUE_SFTP_PASSWORD,
    INGEST_DIR,
)

class BlueSource(RGBY_sources):

    def __init__(
            self,
            sftp_server: str,
            sftp_port: int = 22,
            sftp_name: str | None = None,
            sftp_user: str | None = None,
            sftp_password: str | None = None,
    ):
        super().__init__(
            sftp_server,
            sftp_port,
            sftp_name,
            sftp_user,
            sftp_password,
        )

    def download(self, recording) -> str:
        """Download a recording from the Blue Linux server."""

        filename = recording["filename"]
        call_date = recording["call_date"]

        remote_path = f"/home/archive/DEBT/{call_date}/{filename}"
        local_path = INGEST_DIR / filename

        transport = paramiko.Transport(
            (BLUE_SFTP_SERVER, 22)
        )

        try:
            transport.connect(
                username=BLUE_SFTP_NAME,
                password=BLUE_SFTP_PASSWORD,
            )

            sftp = paramiko.SFTPClient.from_transport(transport)

            try:
                INGEST_DIR.mkdir(parents=True, exist_ok=True)

                sftp.get(
                    remote_path,
                    str(local_path),
                )

                return str(local_path)

            finally:
                sftp.close()

        finally:
            transport.close()

    def get_recording(self, call: dict) -> dict:
        return {
            "filename": call.get("location"),
            "call_date": call.get("call_date"),
        }


    def metadata(self, call: dict) -> dict:

        return {
            "uuid": call.get("call_id"),
            "agent_name": call.get("agent_name"),
            "lead_phone": call.get("lead_phone"),
            "call_date": call.get("call_date"),
        }