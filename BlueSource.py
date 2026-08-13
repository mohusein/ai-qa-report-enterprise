from RGBY_sources import RGBY_sources
import paramiko
from pathlib import Path

# get the host data from the config file
from config import (
    BLUE_DB_HOST,
    BLUE_DB_NAME,
    BLUE_DB_PORT,
    BLUE_DB_USER,
    BLUE_DB_PASSWORD,
    INGEST_DIR,
)

class BlueSource(RGBY_sources):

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
        """Download a recording from the Blue Linux server."""

        filename = recording["filename"]
        call_date = recording["call_date"]

        remote_path = f"/home/archive/DEBT/{call_date}/{filename}"
        local_path = INGEST_DIR / filename

        transport = paramiko.Transport(
            (BLUE_DB_HOST, 22)
        )

        try:
            transport.connect(
                username=BLUE_DB_USER,
                password=BLUE_DB_PASSWORD,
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

    def get_recording(self, call: dict):
        def get_recording(self, call: dict) -> dict:
            return {
                "filename": call.get("location"),
                "call_date": call.get("call_date"),
            }

    def download(self, recording) -> str:

        filename = recording["filename"]
        call_date = recording["call_date"]

        # get the absolute folder path from the blue db
        #remote_path = f"/home/recordings/VA{call_date}/{filename}"

        local_path = INGEST_DIR / filename

        ftp = FTP()

        try:
            ftp.connect(
                GREEN_DB_HOST,
                GREEN_DB_PORT,
                timeout=30,
            )

            ftp.login(
                GREEN_DB_USER,
                GREEN_DB_PASSWORD,
            )

            INGEST_DIR.mkdir(parents=True, exist_ok=True)

            with open(local_path, "wb") as output_file:
                ftp.retrbinary(
                    f"RETR {remote_path}",
                    output_file.write,
                )

            return str(local_path)

        finally:
            ftp.quit()

    def metadata(self, call: dict) -> dict:

        return {
            "uuid": call.get("call_id"),
            "agent_name": call.get("agent_name"),
            "lead_phone": call.get("lead_phone"),
            "call_date": call.get("call_date"),
        }