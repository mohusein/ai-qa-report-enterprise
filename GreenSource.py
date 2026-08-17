"""
concrete class for green VICIdial server

"""


from RGBY_sources import RGBY_sources
import paramiko
from pathlib import Path

# get the host data from the config file
from config import (
    GREEN_SFTP_SERVER,
    GREEN_SFTP_NAME,
    GREEN_SFTP_PORT,
    GREEN_SFTP_USER,
    GREEN_SFTP_PASSWORD,
    INGEST_DIR,
)

class GreenSource(RGBY_sources):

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
        """Download a recording from the Green Linux server."""

        filename = recording["filename"]
        call_date = recording["call_date"]

        remote_path = f"/home/recordings/DEBT_MAG{call_date}/{filename}"
        local_path = INGEST_DIR / filename

        transport = paramiko.Transport(
            (GREEN_SFTP_SERVER, 22)
        )

        try:
            transport.connect(
                username=GREEN_SFTP_USER,
                password=GREEN_SFTP_PASSWORD,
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
        """
        Convert Green call information into the metadata
        expected by the QA pipeline.
        """
        return {
            "uuid": call.get("call_id"),
            "agent_name": call.get("agent_name"),
            "lead_phone": call.get("lead_phone"),
            "call_date": call.get("call_date"),
        }


