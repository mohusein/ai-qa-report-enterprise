from RGBY_sources import RGBY_sources
import paramiko
from pathlib import Path

# get the host data from the config file
from config import (
    GREEN_DB_HOST,
    GREEN_DB_NAME,
    GREEN_DB_PORT,
    GREEN_DB_USER,
    GREEN_DB_PASSWORD,
    INGEST_DIR,
)

class GreenSource(RGBY_sources):

    def __init__(
            self,
            db_host: str,
            db_port: int = 22,
            db_name: str | None = None,
            db_user: str | None = None,
            db_password: str | None = None,
    ):
        super().__init__(
            db_host,
            db_port,
            db_name,
            db_user,
            db_password,
        )

    def download(self, recording) -> str:
        """Download a recording from the Green Linux server."""

        filename = recording["filename"]
        call_date = recording["call_date"]

        remote_path = f"/home/recordings/DEBT_MAG{call_date}/{filename}"
        local_path = INGEST_DIR / filename

        transport = paramiko.Transport(
            (GREEN_DB_HOST, 22)
        )

        try:
            transport.connect(
                username=GREEN_DB_USER,
                password=GREEN_DB_PASSWORD,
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

    def get_call(self, call_id: str) -> dict | None:
        calls = self.get_calls()

        for call in calls:
            if call.get("call_id") == call_id:
                return call

        return None

    def get_recording(self, call: dict) -> dict:
        return {
            "filename": call.get("location"),
            "call_date": call.get("call_date"),
        }

    def download(self, recording) -> str:
        """Download a recording from the Green Linux server."""

        filename = recording["filename"]
        call_date = recording["call_date"]

        remote_path = f"/home/recordings/DEBT_MAG{call_date}/{filename}"
        local_path = INGEST_DIR / filename

        transport = paramiko.Transport(
            (GREEN_DB_HOST, 22)
        )

        try:
            transport.connect(
                username=GREEN_DB_USER,
                password=GREEN_DB_PASSWORD,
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


