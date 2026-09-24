"""Incremental ingestion from an HTTP directory-index recording archive."""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

from config import (
    HTTP_ARCHIVE_BASE_URL,
    HTTP_ARCHIVE_LOOKBACK_DAYS,
    HTTP_ARCHIVE_MAX_DOWNLOADS_PER_RUN,
    HTTP_ARCHIVE_PASSWORD,
    HTTP_ARCHIVE_SOURCE_NAME,
    HTTP_ARCHIVE_TIMEOUT_SECONDS,
    HTTP_ARCHIVE_USERNAME,
    INGEST_DIR,
)
from db import get_connection, init_db, observe_remote_recording, update_ingestion_status
from file_parser import parse_filename
from ingestion.sftp_connector import sha256_file


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.casefold() == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


@dataclass(frozen=True)
class HTTPRecording:
    url: str
    filename: str
    size: int
    modified_at: int


class HTTPArchiveConnector:
    def __init__(
        self,
        base_url: str = HTTP_ARCHIVE_BASE_URL,
        source_name: str = HTTP_ARCHIVE_SOURCE_NAME,
    ):
        self.base_url = base_url.rstrip("/")
        self.source_name = source_name

    def _request(self, url: str, method: str = "GET") -> Request:
        headers = {"User-Agent": "AI-QA-Archive-Ingestion/1.0"}
        if HTTP_ARCHIVE_USERNAME:
            token = base64.b64encode(
                f"{HTTP_ARCHIVE_USERNAME}:{HTTP_ARCHIVE_PASSWORD}".encode()
            ).decode()
            headers["Authorization"] = f"Basic {token}"
        return Request(url, headers=headers, method=method)

    def _open(self, url: str):
        return urlopen(self._request(url), timeout=HTTP_ARCHIVE_TIMEOUT_SECONDS)

    def _head(self, url: str):
        return urlopen(
            self._request(url, method="HEAD"),
            timeout=HTTP_ARCHIVE_TIMEOUT_SECONDS,
        )

    def discover_date(self, archive_date: date) -> list[HTTPRecording]:
        directory_url = f"{self.base_url}/{archive_date.isoformat()}/"
        with self._open(directory_url) as response:
            parser = _LinkParser()
            parser.feed(response.read().decode("iso-8859-1", errors="replace"))

        recordings = []
        for href in parser.links:
            filename = Path(unquote(urlparse(href).path)).name
            suffix = Path(filename).suffix.casefold()
            if suffix and suffix not in {".mp3", ".wav", ".gsm", ".ogg", ".flac", ".m4a", ".aac"}:
                continue
            file_url = urljoin(directory_url, href)
            with self._head(file_url) as response:
                size = int(response.headers.get("Content-Length") or 0)
                modified = response.headers.get("Last-Modified")
                modified_at = int(
                    parsedate_to_datetime(modified).timestamp()
                    if modified else datetime.now(timezone.utc).timestamp()
                )
            recordings.append(HTTPRecording(file_url, filename, size, modified_at))
        return recordings

    def sync(self, dates: list[date] | None = None) -> dict:
        init_db()
        INGEST_DIR.mkdir(parents=True, exist_ok=True)
        dates = dates or [
            date.today() - timedelta(days=offset)
            for offset in range(HTTP_ARCHIVE_LOOKBACK_DAYS)
        ]
        stats = {"observed": 0, "downloaded": 0, "skipped": 0, "failed": 0}
        conn = get_connection()
        try:
            for archive_date in dates:
                try:
                    recordings = self.discover_date(archive_date)
                except Exception:
                    stats["failed"] += 1
                    continue
                for remote in recordings:
                    stats["observed"] += 1
                    metadata = parse_filename(remote.filename)
                    row = observe_remote_recording(
                        conn,
                        source=self.source_name,
                        remote_path=remote.url,
                        filename=remote.filename,
                        remote_size=remote.size,
                        remote_modified_at=remote.modified_at,
                        metadata=metadata,
                    )
                    eligible = (
                        row["status"] in {"discovered", "download_failed"}
                        and row["stable_observations"] >= 2
                        and stats["downloaded"] < HTTP_ARCHIVE_MAX_DOWNLOADS_PER_RUN
                    )
                    if not eligible:
                        stats["skipped"] += 1
                        continue
                    destination = INGEST_DIR / f"{row['ingestion_id']}-{remote.filename}"
                    temporary = destination.with_suffix(destination.suffix + ".part")
                    try:
                        update_ingestion_status(conn, row["ingestion_id"], "downloading")
                        with self._open(remote.url) as source, temporary.open("wb") as target:
                            while chunk := source.read(1024 * 1024):
                                target.write(chunk)
                        if remote.size and temporary.stat().st_size != remote.size:
                            raise IOError("Downloaded size does not match HTTP source.")
                        os.replace(temporary, destination)
                        update_ingestion_status(
                            conn,
                            row["ingestion_id"],
                            "queued",
                            checksum=sha256_file(destination),
                            local_path=str(destination),
                        )
                        stats["downloaded"] += 1
                    except Exception as exc:
                        temporary.unlink(missing_ok=True)
                        destination.unlink(missing_ok=True)
                        update_ingestion_status(
                            conn, row["ingestion_id"], "download_failed",
                            error=str(exc)[:1000],
                        )
                        stats["failed"] += 1
        finally:
            conn.close()
        return stats
