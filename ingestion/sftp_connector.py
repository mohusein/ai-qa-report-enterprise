"""Secure, incremental SFTP recording discovery and download."""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo
from pathlib import Path, PurePosixPath

from development_mode import DevelopmentMode
from download_heartbeat import DownloadHeartbeat
from config import INGESTION_WORKER_STALE_MINUTES

from config import (
    INGEST_DIR, SFTP_HOST, SFTP_KNOWN_HOSTS_FILE, SFTP_LOOKBACK_DAYS,
    SFTP_MAX_ATTEMPTS, SFTP_MAX_DOWNLOADS_PER_RUN, SFTP_MIN_FILE_AGE_SECONDS,
    SFTP_PORT, SFTP_PRIVATE_KEY_FILE, SFTP_ROOT, SFTP_USERNAME,
    SFTP_SOURCE_NAME, SFTP_SOURCE_TIMEZONE, DIALER_SERVERS
)


from db import get_connection, init_db, observe_remote_recording, update_ingestion_status
from file_parser import parse_filename
from ingestion.metadata_client import MetadataClient, NullMetadataClient


@dataclass(frozen=True)
class RemoteRecording:
    path: str
    filename: str
    size: int
    modified_at: int


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SFTPRecordingConnector:
    def __init__(
            self,
            dialer: str,
            metadata_client: MetadataClient | None = None,
    ):
        self.metadata_client = metadata_client or NullMetadataClient()

        if dialer not in DIALER_SERVERS:
            raise ValueError(
                f"Unknown dialer: {dialer}. "
                f"Available dialers: {', '.join(DIALER_SERVERS)}"
            )

        self.dialer = dialer
        self.server = DIALER_SERVERS[dialer]

        self.source_name = self.server["name"] or dialer
        self.ssh = None
        self.sftp = None

        self.root = self.server["root"]
        self.program = self.server["program"]

    def connect(self):
        if not all(
                (
                        self.server["host"],
                        self.server["username"],
                        self.server["password"],
                )
        ):
            raise RuntimeError(
                f"{self.dialer} is missing SFTP host, username, or password."
            )

        import paramiko

        ssh = paramiko.SSHClient()

        # We still verify the server host key when a known-hosts file is
        # configured. Otherwise, fail rather than silently trusting an unknown
        # server.
        if SFTP_KNOWN_HOSTS_FILE:
            ssh.load_host_keys(SFTP_KNOWN_HOSTS_FILE)
            ssh.set_missing_host_key_policy(paramiko.RejectPolicy())
        else:
            raise RuntimeError(
                "SFTP_KNOWN_HOSTS_FILE must be configured for secure SFTP connections."
            )

        ssh.connect(
            hostname=self.server["host"],
            port=self.server["port"],
            username=self.server["username"],
            password=self.server["password"],
            look_for_keys=False,
            allow_agent=False,
            timeout=20,
            banner_timeout=20,
            auth_timeout=20,
        )

        self.ssh = ssh
        self.sftp = ssh.open_sftp()

        return self

    def close(self):
        if self.sftp:
            self.sftp.close()
        if self.ssh:
            self.ssh.close()

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def date_directories(
            self,
            now: datetime | None = None,
    ) -> list[str]:
        if self.sftp is None:
            raise RuntimeError("SFTP connection is not open.")

        current = now or datetime.now(timezone.utc)
        cutoff = current.date() - timedelta(days=SFTP_LOOKBACK_DAYS)

        directories: list[str] = []

        try:
            entries = self.sftp.listdir_attr(self.root)
        except OSError as exc:
            raise RuntimeError(
                f"Unable to read recording root for {self.dialer}: {self.root}"
            ) from exc

        for entry in entries:
            if not stat.S_ISDIR(entry.st_mode):
                continue

            try:
                folder_date = datetime.strptime(
                    entry.filename,
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                continue

            if folder_date >= cutoff:
                directories.append(
                    str(PurePosixPath(self.root) / entry.filename)
                )

        return sorted(directories)

    def discover(self, now: datetime | None = None) -> list[RemoteRecording]:
        if self.sftp is None:
            raise RuntimeError("SFTP connection is not open.")

        found: list[RemoteRecording] = []

        # Newest date folders first.
        directories = sorted(
            self.date_directories(now),
            reverse=True,
        )

        # We do not need to inventory the entire SFTP server on every sync.
        # only get a maximum of 200 recordings
        discovery_limit = max(SFTP_MAX_DOWNLOADS_PER_RUN * 2, 200)

        for directory in directories:
            try:
                entries = self.sftp.listdir_attr(directory)
            except OSError:
                continue

            # Newest recordings first.
            entries = sorted(
                entries,
                key=lambda entry: int(entry.st_mtime),
                reverse=True,
            )

            for entry in entries:
                if not stat.S_ISREG(entry.st_mode):
                    continue

                suffix = Path(entry.filename).suffix.casefold()
                if suffix and suffix not in {".mp3", ".wav", ".gsm", ".ogg", ".flac", ".m4a", ".aac"}:
                    continue

                found.append(
                    RemoteRecording(
                        path=str(
                            PurePosixPath(directory) / entry.filename
                        ),
                        filename=entry.filename,
                        size=int(entry.st_size),
                        modified_at=int(entry.st_mtime),
                    )
                )

                # Stop scanning the server once we have enough work.
                if len(found) >= discovery_limit:
                    return found

        return found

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

    def sync_once(
            self,
            now: datetime | None = None,
            *,
            development_mode: DevelopmentMode | None = None,
            category: str = "continuous",
    ) -> dict[str, int]:
        if self.sftp is None:
            raise RuntimeError("SFTP connection is not open")

        init_db()
        conn = get_connection()

        stats: dict[str, int] = {
            "observed": 0,
            "downloaded": 0,
            "skipped": 0,
            "failed": 0,
        }

        try:
            for remote in self.discover(now):
                stats["observed"] += 1
                ingestion_id: int | None = None
                download_token: str | None = None

                try:
                    parsed: dict[str, Any] = parse_filename(
                        remote.filename
                    )
                    api_metadata: dict[str, Any] = (
                        self.metadata_client.lookup(
                            source_call_id=parsed.get("source_call_id"),
                            record_id=parsed.get("record_id"),
                        )
                    )

                    metadata: dict[str, Any] = {
                        **parsed,
                        **api_metadata,
                        "vicidial_system": self.dialer,
                        "dialer_source": self.dialer,
                        "dialer": self.dialer,
                        "program": self.program,
                        "calibration_program": self.program,
                    }

                    row = observe_remote_recording(
                        conn,
                        source=self.source_name,
                        remote_path=remote.path,
                        filename=remote.filename,
                        remote_size=remote.size,
                        remote_modified_at=remote.modified_at,
                        metadata=metadata,
                    )
                    conn.commit()

                    ingestion_id = row["ingestion_id"]
                    current: datetime = (
                            now or datetime.now(timezone.utc)
                    )
                    age: float = (
                            current.timestamp() - remote.modified_at
                    )

                    is_eligible: bool = (
                            row["status"]
                            in {"discovered", "download_failed"}
                            and row["stable_observations"] >= 2
                            and age >= SFTP_MIN_FILE_AGE_SECONDS
                            and row["download_attempts"] < SFTP_MAX_ATTEMPTS
                            and stats["downloaded"]
                            < SFTP_MAX_DOWNLOADS_PER_RUN
                    )

                    is_approved: bool = is_eligible

                    if is_eligible and development_mode is not None:
                        raw_duration: Any = metadata.get(
                            "audio_duration_seconds"
                        )

                        if raw_duration is None:
                            raw_duration = metadata.get("duration_seconds")

                        if raw_duration is None:
                            raw_duration = metadata.get("duration")

                        if raw_duration is None:
                            is_approved = False
                            print(
                                f"Skipped {ingestion_id}: "
                                "duration metadata is unavailable.",
                                flush=True,
                            )
                        else:
                            candidate: dict[str, Any] = {
                                **metadata,
                                "ingestion_id": ingestion_id,
                                "filename": remote.filename,
                                "remote_path": remote.path,
                                "audio_duration_seconds": raw_duration,
                            }

                            is_approved = development_mode._approve_call(
                                candidate,
                                category,
                            )

                    if is_approved:
                        candidate_token: str = uuid4().hex

                        cursor = conn.execute(
                            """UPDATE IngestedRecordings
                               SET status='downloading',
                                   processing_token=?,
                                   download_attempts=
                                       COALESCE(download_attempts, 0)+1,
                                   attempts=COALESCE(attempts, 0)+1,
                                   last_error=NULL,
                                   updated_at=?
                               WHERE ingestion_id=?
                                 AND status IN (
                                     'discovered', 'download_failed'
                                 )
                                 AND processing_token IS NULL
                                 AND COALESCE(download_attempts, 0) < ?""",
                            (
                                candidate_token,
                                datetime.now(timezone.utc).isoformat(),
                                ingestion_id,
                                SFTP_MAX_ATTEMPTS,
                            ),
                        )

                        is_claimed: bool = cursor.rowcount == 1
                        conn.commit()

                        if is_claimed:
                            download_token = candidate_token

                            destination, checksum = (
                                self._download_recording(
                                    remote,
                                    ingestion_id,
                                )
                            )

                            is_queued: bool = update_ingestion_status(
                                conn,
                                ingestion_id,
                                "queued",
                                checksum=checksum,
                                local_path=str(destination),
                                processing_token=download_token,
                            )

                            if not is_queued:
                                raise RuntimeError(
                                    "Download ownership expired; "
                                    "recording was not queued"
                                )

                            stats["downloaded"] += 1
                        else:
                            stats["skipped"] += 1
                    else:
                        stats["skipped"] += 1

                except Exception as exc:
                    conn.rollback()

                    if (
                            ingestion_id is not None
                            and download_token is not None
                    ):
                        update_ingestion_status(
                            conn,
                            ingestion_id,
                            "download_failed",
                            error=f"{type(exc).__name__}: {exc}"[:1000],
                            processing_token=download_token,
                        )

                    stats["failed"] += 1
                    print(
                        f"Download failed: {remote.filename}: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )

        finally:
            conn.close()

        return stats
