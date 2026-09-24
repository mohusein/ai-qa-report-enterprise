"""Secure, incremental SFTP recording discovery and download."""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path, PurePosixPath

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

    def sync_once(self, now: datetime | None = None) -> dict:
        if self.sftp is None:
            raise RuntimeError("SFTP connection is not open.")
        init_db()
        INGEST_DIR.mkdir(parents=True, exist_ok=True)
        conn = get_connection()
        stats = {"observed": 0, "downloaded": 0, "skipped": 0, "failed": 0}
        try:
            for remote in self.discover(now):
                stats["observed"] += 1
                parsed = parse_filename(remote.filename)
                api_metadata = self.metadata_client.lookup(
                    source_call_id=parsed.get("source_call_id"),
                    record_id=parsed.get("record_id"),
                )

                metadata = {
                    **parsed,
                    **api_metadata,

                    "vicidial_system": self.dialer,
                    "dialer_source": self.dialer,
                    "dialer": self.dialer,

                    "program": self.program,
                    "calibration_program": self.program,
                }

                row = observe_remote_recording(
                    conn, source=self.source_name, remote_path=remote.path,
                    filename=remote.filename, remote_size=remote.size,
                    remote_modified_at=remote.modified_at, metadata=metadata,
                )
                age = int((now or datetime.now(timezone.utc)).timestamp()) - remote.modified_at
                eligible = (
                    row["status"] in {"discovered", "download_failed"}
                    and row["stable_observations"] >= 2
                    and age >= SFTP_MIN_FILE_AGE_SECONDS
                    and row["download_attempts"] < SFTP_MAX_ATTEMPTS
                    and stats["downloaded"] < SFTP_MAX_DOWNLOADS_PER_RUN
                )
                if not eligible:
                    stats["skipped"] += 1
                    continue

                destination = INGEST_DIR / f"{row['ingestion_id']}-{remote.filename}"
                temporary = destination.with_suffix(destination.suffix + ".part")
                try:
                    update_ingestion_status(conn, row["ingestion_id"], "downloading")
                    self.sftp.get(remote.path, str(temporary))
                    if temporary.stat().st_size != remote.size:
                        raise IOError("Downloaded file size does not match the SFTP source.")
                    os.replace(temporary, destination)
                    checksum = sha256_file(destination)
                    update_ingestion_status(
                        conn, row["ingestion_id"], "queued",
                        checksum=checksum, local_path=str(destination),
                    )
                    stats["downloaded"] += 1
                except Exception as exc:
                    temporary.unlink(missing_ok=True)
                    destination.unlink(missing_ok=True)
                    update_ingestion_status(
                        conn, row["ingestion_id"], "download_failed", error=str(exc)[:1000]
                    )
                    stats["failed"] += 1
        finally:
            conn.close()
        return stats
