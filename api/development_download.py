"""Ownership-aware development downloads, including compatibility with older workers."""
from __future__ import annotations
import os
from pathlib import Path, PurePosixPath
from config import INGEST_DIR
from db import ALLOWED_STATUSES, utc_now
from ingestion.sftp_connector import SFTPRecordingConnector as BaseConnector, RemoteRecording, sha256_file

class SFTPRecordingConnector(BaseConnector):
    def _download_recording(
        self,
        remote: RemoteRecording,
        ingestion_id: int,
    ) -> tuple[Path, str]:
        if self.sftp is None:
            raise RuntimeError("SFTP connection is not open")

        INGEST_DIR.mkdir(parents=True, exist_ok=True)

        safe_filename: str = PurePosixPath(remote.filename).name
        destination: Path = (
            INGEST_DIR / f"{ingestion_id}-{safe_filename}"
        )

        from uuid import uuid4

        temporary: Path = destination.with_name(
            f"{destination.name}.{uuid4().hex}.part"
        )

        try:
            before = self.sftp.stat(remote.path)

            is_source_unchanged: bool = (
                int(before.st_size) == remote.size
                and int(before.st_mtime) == remote.modified_at
            )

            if not is_source_unchanged:
                raise IOError("Recording changed since discovery")

            self.sftp.get(remote.path, str(temporary))

            after = self.sftp.stat(remote.path)

            is_download_valid: bool = (
                temporary.stat().st_size == remote.size
                and int(after.st_size) == remote.size
                and int(after.st_mtime) == remote.modified_at
            )

            if not is_download_valid:
                raise IOError("Recording changed during download")

            checksum: str = sha256_file(temporary)
            os.replace(temporary, destination)

            return destination, checksum

        finally:
            temporary.unlink(missing_ok=True)

def update_ingestion_status(
    conn,
    ingestion_id,
    status,
    *,
    checksum=None,
    local_path=None,
    error=None,
    processing_token: str | None = None,
) -> bool:
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid ingestion status: {status}")

    ownership_condition: str
    ownership_parameters: tuple

    if processing_token is None:
        ownership_condition = "processing_token IS NULL"
        ownership_parameters = ()
    elif processing_token:
        ownership_condition = "processing_token=?"
        ownership_parameters = (processing_token,)
    else:
        return False

    cursor = conn.execute(
        """UPDATE IngestedRecordings
           SET status=?,
               checksum_sha256=COALESCE(?, checksum_sha256),
               local_path=COALESCE(?, local_path),
               last_error=?,
               attempts=COALESCE(attempts, 0)
                   + CASE WHEN ? IN ('downloading','transcribing','processing')
                          THEN 1 ELSE 0 END,
               download_attempts=COALESCE(download_attempts, 0)
                   + CASE WHEN ?='downloading' THEN 1 ELSE 0 END,
               processing_attempts=COALESCE(processing_attempts, 0)
                   + CASE WHEN ? IN ('transcribing','processing')
                          THEN 1 ELSE 0 END,
               processing_token=CASE
                   WHEN ? IN ('transcribing','processing')
                   THEN processing_token
                   ELSE NULL
               END,
               next_attempt_at=NULL,
               updated_at=?
           WHERE ingestion_id=? AND """ + ownership_condition,
        (
            status,
            checksum,
            local_path,
            error,
            status,
            status,
            status,
            status,
            utc_now(),
            ingestion_id,
        ) + ownership_parameters,
    )

    updated: bool = cursor.rowcount == 1

    if updated:
        conn.commit()
    else:
        conn.rollback()

    return updated
