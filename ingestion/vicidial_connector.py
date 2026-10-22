"""Read recording URLs from VICIdial and download them into the QA queue."""
from __future__ import annotations
from collections.abc import Iterator

import hashlib
import json
import logging
import os
import re
from ftplib import FTP, FTP_TLS
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse, urlunparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import config

from config import (
    INGEST_DIR,
    VICIDIAL_DB_CONNECT_TIMEOUT,
    VICIDIAL_DB_HOST,
    VICIDIAL_DB_NAME,
    VICIDIAL_DB_PASSWORD,
    VICIDIAL_DB_PORT,
    VICIDIAL_DB_USER,
    VICIDIAL_HTTP_TIMEOUT,
    VICIDIAL_FTP_TIMEOUT,
    VICIDIAL_LOOKBACK_DAYS,
    VICIDIAL_MAX_ATTEMPTS,
    VICIDIAL_MAX_DOWNLOADS_PER_RUN,
    VICIDIAL_RECORDING_BASE_URL,
    VICIDIAL_SOURCE_NAME,
    VICIDIAL_SOURCE_TIMEZONE,
)
from db import get_connection, init_db, observe_remote_recording, update_ingestion_status, utc_now
from ingestion.boberdoo_client import resolve_boberdoo_client
from dispositions import normalize_disposition
from file_parser import parse_filename
from calibration_routing import select_calibration, log_resolution

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VicidialRecording:
    recording_id: str
    filename: str
    location: str
    start_time: datetime | None
    length_in_sec: int
    lead_id: str | None
    agent_username: str | None
    vicidial_id: str | None
    end_time: datetime | None = None
    caller_phone: str | None = None
    linkedid: str | None = None
    interaction_id: str | None = None
    session_id: str | None = None
    conversation_id: str | None = None
    source_program: str | None = None
    hangup_disposition: str | None = None
    hangup_cause: str | None = None
    termination_reason: str | None = None
    call_status: str | None = None
    disconnected_by: str | None = None
    uniqueid: str | None = None
    answered_status: str | None = None
    voicemail_detected: str | None = None
    campaign_id: str | None = None
    user_group: str | None = None
    transfer_status: str | None = None
    source_table: str | None = None
    list_id: str | None = None
    source_id: str | None = None
    vendor_lead_code: str | None = None
    campaign_name: str | None = None
    agent_name: str | None = None
    lead_first_name: str | None = None
    lead_last_name: str | None = None
    customer_name: str | None = None
    client_metadata: dict | None = None
    raw_disposition: str | None = None
    canonical_disposition: str | None = None
    disposition_description: str | None = None
    disposition_resolution_status: str | None = None
    disposition_source_table: str | None = None
    disposition_source_call_id: str | None = None
    qa_disposition_eligible: bool = False


def source_route(source: str) -> dict | None:
    """Return one administrator-defined route; never infer from a filename."""
    return config.VICIDIAL_SOURCE_ROUTES.get((source or "").strip().casefold())


def build_ftp_path(route: dict, call_date: datetime, filename: str) -> str:
    """Build and validate a source-owned FTP path from database metadata."""
    if not call_date:
        raise ValueError("Recording call date is missing.")
    if not filename or filename != Path(filename).name or ".." in filename:
        raise ValueError("Recording filename is unsafe.")
    root = PurePosixPath(str(route["ftp_root"]))
    template = str(route["ftp_path_template"])
    try:
        rendered = template.format(
            date=call_date.strftime(str(route["ftp_date_format"])),
            filename=filename,
        )
    except (KeyError, ValueError) as exc:
        raise ValueError("FTP path template is invalid.") from exc
    candidate = PurePosixPath(rendered)
    if ".." in candidate.parts or not candidate.is_absolute():
        raise ValueError("FTP path is unsafe.")
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("FTP path is outside the configured source root.") from exc
    return candidate.as_posix()


def resolve_source_metadata(metadata: dict, route: dict) -> dict:
    """Resolve client/program through administrator-owned DB metadata mappings."""
    resolved = {
        "client_resolution_method": "configured_dialer_fallback",
    }
    try:
        mappings = json.loads(config.VICIDIAL_CLIENT_MAPPING_JSON or "{}")
    except json.JSONDecodeError:
        mappings = {}
    if not isinstance(mappings, dict):
        mappings = {}
    keys = (
        ("campaign_id", metadata.get("campaign_id")),
        ("list_id", metadata.get("list_id")),
        ("source_id", metadata.get("source_id")),
        ("vendor_lead_code", metadata.get("vendor_lead_code")),
    )
    for kind, value in keys:
        result = mappings.get(kind, {}).get(str(value)) if value not in (None, "") else None
        if isinstance(result, dict):
            return {**resolved, **result, "client_resolution_method": kind}
    return resolved


def _sql_identifier(value: str, *, required: bool = False) -> str | None:
    value = (value or "").strip()
    if not value and not required:
        return None
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Unsafe or missing source-schema identifier: {value!r}")
    return f"`{value}`"


def _select_column(value: str, alias: str, *, required: bool = False) -> str:
    identifier = _sql_identifier(value, required=required)
    return f"{identifier} AS `{alias}`" if identifier else f"NULL AS `{alias}`"


def _rewrite_recording_url(location: str) -> str:
    """Apply administrator-owned per-system URL rewrites before validation."""
    try:
        rules = json.loads(config.VICIDIAL_URL_REWRITE_RULES or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError("VICIDIAL_URL_REWRITE_RULES must be valid JSON.") from exc
    if not isinstance(rules, dict):
        raise ValueError("VICIDIAL_URL_REWRITE_RULES must be a JSON object.")
    rewritten = location
    for internal, external in rules.items():
        if not isinstance(internal, str) or not isinstance(external, str):
            raise ValueError("Recording URL rewrite keys and values must be strings.")
        rewritten = rewritten.replace(internal, external, 1)
    return rewritten


def _safe_recording_url(location: str) -> str:
    """Allow downloads only from the explicitly configured archive."""
    location = _rewrite_recording_url(location)
    candidate = urlparse(location)
    allowed = urlparse(VICIDIAL_RECORDING_BASE_URL)
    if candidate.scheme not in {"http", "https"}:
        raise ValueError("Recording location must use HTTP or HTTPS.")
    if (candidate.scheme, candidate.hostname, candidate.port) != (
        allowed.scheme,
        allowed.hostname,
        allowed.port,
    ):
        raise ValueError("Recording location is outside VICIDIAL_RECORDING_BASE_URL.")
    allowed_path = allowed.path.rstrip("/") + "/"
    if not candidate.path.startswith(allowed_path):
        raise ValueError("Recording location is outside the configured archive path.")
    if ".." in unquote(candidate.path).split("/"):
        raise ValueError("Recording location contains an unsafe path.")
    if candidate.username or candidate.password or candidate.query or candidate.fragment:
        raise ValueError("Recording location contains unsupported URL components.")
    return location


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class VicidialRecordingConnector:
    def __init__(self, source_name: str = VICIDIAL_SOURCE_NAME, route: dict | None = None,
                 max_downloads: int | None = None):
        self.route = route
        self.source_color = str(route.get("color")) if route else None
        self.source_name = (
            f"vicidial_{self.source_color.casefold()}" if self.source_color else source_name
        )
        self.max_downloads = max(1, max_downloads or VICIDIAL_MAX_DOWNLOADS_PER_RUN)

    def connect_source(self):
        host = self.route.get("db_host") if self.route else VICIDIAL_DB_HOST
        port = self.route.get("db_port") if self.route else VICIDIAL_DB_PORT
        name = self.route.get("db_name") if self.route else VICIDIAL_DB_NAME
        user = self.route.get("db_user") if self.route else VICIDIAL_DB_USER
        password = self.route.get("db_password") if self.route else VICIDIAL_DB_PASSWORD
        if not all((host, user, password)):
            raise RuntimeError(
                f"{self.source_color or 'VICIdial'} database credentials are not configured."
            )
        import pymysql

        return pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=name,
            connect_timeout=VICIDIAL_DB_CONNECT_TIMEOUT,
            read_timeout=VICIDIAL_DB_CONNECT_TIMEOUT,
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
        )

    def discover(self, source_conn) -> Iterator[VicidialRecording]:
        """Fetch recent rows using the configured, validated source schema."""
        if config.VICIDIAL_TRANSFER_ONLY:
            return self._iter_transferred_recordings(source_conn)
        return self._iter_archive_recordings(source_conn)

    def _iter_archive_recordings(self, source_conn) -> Iterator[VicidialRecording]:
        """Page the archive without repeatedly truncating to its oldest page."""
        mappings = (
            (config.VICIDIAL_COL_RECORDING_ID, "recording_id", True),
            (config.VICIDIAL_COL_FILENAME, "filename", False),
            (config.VICIDIAL_COL_LOCATION, "location", True),
            (config.VICIDIAL_COL_START_TIME, "start_time", True),
            (config.VICIDIAL_COL_END_TIME, "end_time", False),
            (config.VICIDIAL_COL_DURATION, "length_in_sec", False),
            (config.VICIDIAL_COL_LEAD_ID, "lead_id", False),
            (config.VICIDIAL_COL_AGENT, "agent_username", False),
            (config.VICIDIAL_COL_CALL_ID, "source_call_id", False),
            (config.VICIDIAL_COL_CALLER_PHONE, "caller_phone", False),
            (config.VICIDIAL_COL_LINKEDID, "linkedid", False),
            (config.VICIDIAL_COL_INTERACTION_ID, "interaction_id", False),
            (config.VICIDIAL_COL_SESSION_ID, "session_id", False),
            (config.VICIDIAL_COL_CONVERSATION_ID, "conversation_id", False),
            (config.VICIDIAL_COL_PROGRAM, "source_program", False),
            (config.VICIDIAL_COL_HANGUP_DISPOSITION, "hangup_disposition", False),
            (config.VICIDIAL_COL_HANGUP_CAUSE, "hangup_cause", False),
            (config.VICIDIAL_COL_TERMINATION_REASON, "termination_reason", False),
            (config.VICIDIAL_COL_CALL_STATUS, "call_status", False),
            (config.VICIDIAL_COL_DISCONNECTED_BY, "disconnected_by", False),
            (config.VICIDIAL_COL_UNIQUEID, "uniqueid", False),
            (config.VICIDIAL_COL_ANSWERED_STATUS, "answered_status", False),
            (config.VICIDIAL_COL_VOICEMAIL_DETECTED, "voicemail_detected", False),
        )
        columns = ", ".join(
            _select_column(column, alias, required=required)
            for column, alias, required in mappings
        )
        table = _sql_identifier(config.VICIDIAL_RECORDING_TABLE, required=True)
        start_column = _sql_identifier(config.VICIDIAL_COL_START_TIME, required=True)
        location_column = _sql_identifier(config.VICIDIAL_COL_LOCATION, required=True)
        sql = f"""SELECT {columns} FROM {table}
                  WHERE {start_column} >= DATE_SUB(NOW(), INTERVAL %s DAY)
                    AND {location_column} IS NOT NULL AND {location_column} <> ''
                  ORDER BY {start_column} ASC, {_sql_identifier(config.VICIDIAL_COL_RECORDING_ID, required=True)} ASC"""
        page_size = max(1, min(500, self.max_downloads * 5))
        offset = 0
        while True:
            with source_conn.cursor() as cursor:
                cursor.execute(sql + " LIMIT %s OFFSET %s",
                               (max(1, VICIDIAL_LOOKBACK_DAYS), page_size, offset))
                rows = cursor.fetchall()
            for row in rows:
                yield VicidialRecording(
                    recording_id=str(row["recording_id"]),
                    filename=(
                        str(row.get("filename") or "").strip()
                        or Path(urlparse(row["location"]).path).name
                    ),
                    location=str(row["location"]),
                    start_time=row.get("start_time"),
                    length_in_sec=int(row.get("length_in_sec") or 0),
                    lead_id=str(row["lead_id"]) if row.get("lead_id") is not None else None,
                    agent_username=row.get("agent_username"),
                    vicidial_id=(
                        str(row["source_call_id"])
                        if row.get("source_call_id") is not None
                        else None
                    ),
                    end_time=row.get("end_time"),
                    caller_phone=str(row["caller_phone"]) if row.get("caller_phone") else None,
                    linkedid=str(row["linkedid"]) if row.get("linkedid") else None,
                    interaction_id=str(row["interaction_id"]) if row.get("interaction_id") else None,
                    session_id=str(row["session_id"]) if row.get("session_id") else None,
                    conversation_id=(
                        str(row["conversation_id"]) if row.get("conversation_id") else None
                    ),
                    source_program=(
                        str(row["source_program"]) if row.get("source_program") else None
                    ),
                    hangup_disposition=row.get("hangup_disposition"),
                    hangup_cause=row.get("hangup_cause"),
                    termination_reason=row.get("termination_reason"),
                    call_status=row.get("call_status"),
                    disconnected_by=row.get("disconnected_by"),
                    uniqueid=str(row["uniqueid"]) if row.get("uniqueid") else None,
                    answered_status=row.get("answered_status"),
                    voicemail_detected=row.get("voicemail_detected"),
                )
            offset += len(rows)
            if len(rows) < page_size:
                return

    def _discover_transferred_recordings(self, source_conn) -> list[VicidialRecording]:
        """Compatibility API for callers that explicitly need a materialized list."""
        return list(self._iter_transferred_recordings(source_conn))

    def _iter_transferred_recordings(self, source_conn) -> Iterator[VicidialRecording]:
        """Find eligible transfers first, then attach their exact recording.

        Boberdoo is deliberately not part of this selection rule. Identity is
        source system + lead_id + uniqueid, preventing cross-call IN-list matches.
        """
        statuses = tuple(config.VICIDIAL_TRACKED_DISPOSITIONS)
        if not statuses:
            return []
        placeholders = ",".join(["%s"] * len(statuses))
        tables = (
            ("vicidial_closer_log", "call_date", "closecallid"),
            ("vicidial_log", "call_date", None),
            ("vicidial_agent_log", "event_time", None),
        )
        with source_conn.cursor() as cursor:
            cursor.execute("SHOW COLUMNS FROM vicidial_list", ())
            lead_columns = {str(row.get("Field") or "").casefold() for row in cursor.fetchall()}
        bbd_select = "leads.bbd_id" if "bbd_id" in lead_columns else "NULL"
        matched_select = "leads.matched_pid" if "matched_pid" in lead_columns else "NULL"
        transfers: dict[tuple[str, str], dict] = {}
        for table, date_column, close_column in tables:
            close_select = f", {close_column} AS closecallid" if close_column else ", NULL AS closecallid"
            sql = f"""SELECT calls.lead_id, calls.uniqueid, calls.user, calls.user_group,
                       calls.campaign_id, calls.status, users.full_name AS agent_name,
                       leads.first_name AS lead_first_name, leads.last_name AS lead_last_name,
                       leads.source_id, leads.vendor_lead_code, leads.list_id,
                       leads.phone_number AS lead_phone,
                       {bbd_select} AS bbd_id, {matched_select} AS matched_pid,
                       calls.{date_column} AS call_date{close_select}
                       FROM {table} AS calls
                       LEFT JOIN vicidial_users AS users ON users.user=calls.user
                       LEFT JOIN vicidial_list AS leads ON leads.lead_id=calls.lead_id
                       WHERE calls.{date_column} >= DATE_SUB(NOW(), INTERVAL %s DAY)
                         AND UPPER(TRIM(calls.status)) IN ({placeholders})
                       ORDER BY calls.{date_column} DESC"""
            with source_conn.cursor() as cursor:
                cursor.execute(sql, (max(1, config.VICIDIAL_LOOKBACK_DAYS), *statuses))
                rows = cursor.fetchall()
            for row in rows:
                campaign = str(row.get("campaign_id") or "").strip().upper()
                if campaign in config.VICIDIAL_EXCLUDED_CAMPAIGNS:
                    continue
                if config.VICIDIAL_ENABLED_CAMPAIGNS and campaign not in config.VICIDIAL_ENABLED_CAMPAIGNS:
                    continue
                key = (str(row.get("lead_id") or ""), str(row.get("uniqueid") or ""))
                if all(key) and key not in transfers:
                    transfers[key] = {**row, "source_table": table}

        # Enrich and emit one recording at a time, oldest call first. Do not
        # hold the first download behind thousands of remote enrichment queries.
        for (lead_id, uniqueid), call in sorted(
            transfers.items(), key=lambda pair: str(pair[1].get("call_date") or "")
        ):
            recording = self._find_recording(source_conn, uniqueid)
            if recording is None and call.get("closecallid"):
                recording = self._find_recording(source_conn, str(call["closecallid"]))
            if recording is None:
                continue
            recording_call_id = str(recording.get("vicidial_id") or uniqueid)
            resolution = self._resolve_final_disposition(
                source_conn, lead_id=lead_id, source_call_id=recording_call_id
            )
            normalized = normalize_disposition(resolution.get("status"), self.source_name)
            eligible = (
                normalized.resolution_status == "RESOLVED"
                and normalized.raw_code == config.VICIDIAL_ELIGIBLE_DISPOSITION
                and normalized.qa_eligible
            )
            logger.info(json.dumps({
                "event": "vicidial_disposition_resolution",
                "source": self.source_name,
                "source_call_id": recording_call_id,
                "raw_disposition": normalized.raw_code,
                "canonical_disposition": normalized.canonical_code,
                "resolution_status": normalized.resolution_status,
                "source_table": resolution.get("source_table"),
                "qa_eligible": eligible,
                "reason": "authoritative_xfer" if eligible else "not_authoritative_xfer",
            }))
            enrichment = self._enrich_call(source_conn, lead_id, call)
            client_metadata = resolve_boberdoo_client(
                source_conn, call_id=uniqueid, lead_id=lead_id,
                bbd_id=enrichment.get("bbd_id"), matched_pid=enrichment.get("matched_pid"),
            )
            location = str(recording.get("location") or recording.get("filename") or "")
            yield VicidialRecording(
                recording_id=str(recording["recording_id"]),
                filename=str(recording.get("filename") or Path(urlparse(location).path).name),
                location=location,
                start_time=recording.get("start_time") or call.get("call_date"),
                end_time=recording.get("end_time"),
                length_in_sec=int(recording.get("length_in_sec") or 0),
                lead_id=lead_id,
                agent_username=call.get("user") or recording.get("user"),
                caller_phone=str(call.get("lead_phone") or "").strip() or None,
                vicidial_id=recording_call_id,
                uniqueid=recording_call_id,
                source_program=call.get("campaign_id"),
                call_status=call.get("status"),
                campaign_id=call.get("campaign_id"),
                user_group=call.get("user_group"),
                transfer_status=str(call.get("status") or "").strip().upper() or None,
                source_table=call.get("source_table"),
                list_id=str(enrichment["list_id"]) if enrichment.get("list_id") is not None else None,
                source_id=enrichment.get("source_id"),
                vendor_lead_code=enrichment.get("vendor_lead_code"),
                campaign_name=enrichment.get("campaign_name"),
                agent_name=call.get("agent_name"),
                lead_first_name=call.get("lead_first_name"),
                lead_last_name=call.get("lead_last_name"),
                customer_name=" ".join(filter(None, (
                    str(call.get("lead_first_name") or "").strip(),
                    str(call.get("lead_last_name") or "").strip(),
                ))) or None,
                client_metadata=client_metadata,
                raw_disposition=normalized.raw_code,
                canonical_disposition=normalized.canonical_code,
                disposition_description=normalized.description,
                disposition_resolution_status=normalized.resolution_status,
                disposition_source_table=resolution.get("source_table"),
                disposition_source_call_id=recording_call_id,
                qa_disposition_eligible=eligible,
            )

    @staticmethod
    def _find_recording(source_conn, vicidial_id: str):
        with source_conn.cursor() as cursor:
            cursor.execute(
                """SELECT recording_id, filename, location, user, start_time,
                          vicidial_id, lead_id,
                          end_time, length_in_sec
                   FROM recording_log
                   WHERE vicidial_id=%s
                   ORDER BY start_time DESC LIMIT 1""",
                (vicidial_id,),
            )
            return cursor.fetchone()

    @staticmethod
    def _resolve_final_disposition(source_conn, *, lead_id: str, source_call_id: str) -> dict:
        """Resolve the final call-level status using verified identifiers.

        Closer records are authoritative when present; outbound call logs are
        next, and agent logs are a last-resort call-level fallback. Phone number
        is deliberately never used.
        """
        lookups = (
            ("vicidial_closer_log", "call_date", "closecallid"),
            ("vicidial_log", "call_date", "uniqueid"),
            ("vicidial_agent_log", "event_time", "uniqueid"),
        )
        for table, timestamp, call_column in lookups:
            with source_conn.cursor() as cursor:
                cursor.execute(
                    f"SELECT status, `{timestamp}` AS resolved_at FROM `{table}` "
                    f"WHERE `{call_column}`=%s AND lead_id=%s "
                    f"ORDER BY `{timestamp}` DESC LIMIT 1",
                    (source_call_id, lead_id),
                )
                row = cursor.fetchone()
            if row and row.get("status") not in (None, ""):
                return {
                    "status": str(row["status"]).strip().upper(),
                    "source_table": table,
                    "resolved_at": row.get("resolved_at"),
                }
        return {"status": None, "source_table": None, "resolved_at": None}

    @staticmethod
    def _enrich_call(source_conn, lead_id: str, call: dict) -> dict:
        result = {}
        result.update({key: call.get(key) for key in (
            "source_id", "vendor_lead_code", "list_id", "bbd_id", "matched_pid"
        ) if call.get(key) is not None})
        lookups = (
            ("SELECT campaign_name FROM vicidial_campaigns WHERE campaign_id=%s LIMIT 1", (call.get("campaign_id"),)),
        )
        for sql, params in lookups:
            try:
                with source_conn.cursor() as cursor:
                    cursor.execute(sql, params)
                    result.update(cursor.fetchone() or {})
            except Exception:
                continue
        return result

    def _download(self, location: str, destination: Path) -> int:
        url = _safe_recording_url(location)
        request = Request(url, headers={"User-Agent": "AI-QA-Ingestion/1.0"})
        total = 0
        with urlopen(request, timeout=VICIDIAL_HTTP_TIMEOUT) as response:
            if getattr(response, "status", 200) != 200:
                raise IOError(f"Recording server returned HTTP {response.status}.")
            with destination.open("wb") as handle:
                while chunk := response.read(1024 * 1024):
                    handle.write(chunk)
                    total += len(chunk)
        if total == 0:
            raise IOError("Recording server returned an empty file.")
        return total

    def _download_ftp(self, remote_path: str, destination: Path) -> int:
        route = self.route
        if not route:
            raise RuntimeError("Unmapped Source")
        if not all((route.get("ftp_host"), route.get("ftp_username"), route.get("ftp_password"))):
            raise RuntimeError(f"{self.source_color} FTP credentials are not configured.")
        client_class = FTP_TLS if route.get("ftp_tls") else FTP
        client = client_class()
        total = 0
        try:
            client.connect(route["ftp_host"], int(route["ftp_port"]), timeout=VICIDIAL_FTP_TIMEOUT)
            client.login(route["ftp_username"], route["ftp_password"])
            client.set_pasv(bool(route.get("ftp_passive", True)))
            if route.get("ftp_tls"):
                client.prot_p()
            with destination.open("wb") as handle:
                def write(chunk: bytes):
                    nonlocal total
                    handle.write(chunk)
                    total += len(chunk)
                client.retrbinary(f"RETR {remote_path}", write)
        except Exception as exc:
            raise IOError(f"{self.source_color} FTP transfer failed ({type(exc).__name__}).") from exc
        finally:
            try:
                client.quit()
            except Exception:
                client.close()
        if total == 0:
            raise IOError(f"{self.source_color} FTP returned an empty file.")
        return total

    def _download_sftp(self, remote_path: str, destination: Path) -> int:
        route = self.route
        if not route:
            raise RuntimeError("Unmapped Source")
        required = (
            route.get("sftp_host"), route.get("sftp_username"),
            route.get("sftp_password"), route.get("sftp_known_hosts_file"),
        )
        if not all(required):
            raise RuntimeError(
                f"{self.source_color} SFTP credentials or known-hosts file are incomplete."
            )
        import paramiko

        client = paramiko.SSHClient()
        client.load_host_keys(str(route["sftp_known_hosts_file"]))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        total = 0
        try:
            client.connect(
                hostname=route["sftp_host"], port=int(route["sftp_port"]),
                username=route["sftp_username"], password=route["sftp_password"],
                look_for_keys=False, allow_agent=False, timeout=VICIDIAL_FTP_TIMEOUT,
            )
            sftp = client.open_sftp()
            try:
                sftp.get(remote_path, str(destination))
            finally:
                sftp.close()
            total = destination.stat().st_size
        except Exception as exc:
            raise IOError(
                f"{self.source_color} SFTP transfer failed ({type(exc).__name__})."
            ) from exc
        finally:
            client.close()
        if total == 0:
            raise IOError(f"{self.source_color} SFTP returned an empty file.")
        return total

    def _source_http_url(self, location: str) -> str | None:
        candidate = urlparse(location or "")
        if candidate.scheme not in {"http", "https"} or not candidate.hostname:
            return None
        if candidate.username or candidate.password or candidate.query or candidate.fragment:
            raise ValueError("Recording URL contains unsupported components.")
        if ".." in unquote(candidate.path).split("/"):
            raise ValueError("Recording URL contains an unsafe path.")
        rewrites = self.route.get("http_rewrites", {}) if self.route else {}
        target_host = rewrites.get(candidate.hostname, candidate.hostname)
        allowed_hosts = set(rewrites.values()) | set(rewrites.keys())
        if allowed_hosts and target_host not in allowed_hosts:
            raise ValueError(f"{self.source_color} recording URL host is not configured.")
        port = f":{candidate.port}" if candidate.port else ""
        return urlunparse(candidate._replace(netloc=f"{target_host}{port}"))

    @staticmethod
    def _validate_audio(path: Path) -> None:
        if not path.exists() or path.stat().st_size == 0:
            raise IOError("Recording server returned an empty file.")
        prefix = path.read_bytes()[:64].lstrip().lower()
        if prefix.startswith((b"<html", b"<!doctype", b"<?xml")):
            raise IOError("Recording server returned a non-audio response.")

    @staticmethod
    def _ftp_filenames(filename: str) -> list[str]:
        safe = Path(filename).name
        if not safe or safe != filename or ".." in safe:
            raise ValueError("Recording filename is unsafe.")
        return [safe] if Path(safe).suffix else [*(safe + ext for ext in (".mp3", ".wav", ".gsm")), safe]

    def _retrieve(self, remote: VicidialRecording, started: datetime, destination: Path):
        errors = []
        http_url = self._source_http_url(remote.location)
        if http_url:
            try:
                size = self._download_url(http_url, destination)
                self._validate_audio(destination)
                return size, "HTTP", http_url
            except Exception as exc:
                destination.unlink(missing_ok=True)
                errors.append(type(exc).__name__)
        for filename in self._ftp_filenames(remote.filename):
            ftp_path = build_ftp_path(self.route, started, filename)
            try:
                protocol = str(self.route.get("recording_protocol") or "ftp").lower()
                if protocol == "sftp":
                    size = self._download_sftp(ftp_path, destination)
                elif protocol in {"ftp", "ftps"}:
                    size = self._download_ftp(ftp_path, destination)
                else:
                    raise ValueError(f"Unsupported recording protocol: {protocol}")
                self._validate_audio(destination)
                method = "SFTP" if protocol == "sftp" else (
                    "FTPS" if self.route.get("ftp_tls") else "FTP"
                )
                return size, method, ftp_path
            except Exception as exc:
                destination.unlink(missing_ok=True)
                errors.append(type(exc).__name__)
        raise IOError(f"{self.source_color} recording retrieval failed ({', '.join(errors)}).")

    def _download_url(self, url: str, destination: Path) -> int:
        request = Request(url, headers={"User-Agent": "AI-QA-Ingestion/1.0"})
        total = 0
        with urlopen(request, timeout=VICIDIAL_HTTP_TIMEOUT) as response:
            if getattr(response, "status", 200) != 200:
                raise IOError(f"Recording server returned HTTP {response.status}.")
            with destination.open("wb") as handle:
                while chunk := response.read(1024 * 1024):
                    handle.write(chunk)
                    total += len(chunk)
        return total

    def sync_once(self) -> dict:
        init_db()
        INGEST_DIR.mkdir(parents=True, exist_ok=True)
        qa_conn = get_connection()
        source_conn = None
        stats = {"observed": 0, "attempted": 0, "downloaded": 0, "skipped": 0,
                 "disposition_excluded": 0, "failed": 0}
        try:
            source_conn = self.connect_source()
            for remote in self.discover(source_conn):
                stats["observed"] += 1
                started = remote.start_time
                if started and started.tzinfo is None:
                    started = started.replace(tzinfo=ZoneInfo(VICIDIAL_SOURCE_TIMEZONE))
                ended = remote.end_time
                if ended and ended.tzinfo is None:
                    ended = ended.replace(tzinfo=ZoneInfo(VICIDIAL_SOURCE_TIMEZONE))
                modified = int(
                    (started or datetime.now(timezone.utc)).timestamp()
                )
                use_ftp = bool(config.ENABLE_VICIDIAL_FTP_RECORDINGS)
                routing_reason = (
                    f"Database source {self.source_color} mapped to {self.source_color} FTP"
                    if use_ftp and self.route else
                    "Unmapped Source" if use_ftp else
                    "Legacy HTTP archive route"
                )
                remote_path = (
                    f"vicidial://{self.source_color.casefold()}/{remote.recording_id}"
                    if use_ftp and self.route else remote.location
                )
                metadata = {
                    "source_dialer": self.source_name,
                    "source_call_id": remote.vicidial_id or remote.recording_id,
                    "record_id": remote.recording_id,
                    "agent_username": remote.agent_username,
                    "lead_id": remote.lead_id,
                    "duration": remote.length_in_sec,
                    "call_started_at": started.isoformat() if started else None,
                    "call_ended_at": ended.isoformat() if ended else None,
                    "lead_phone": remote.caller_phone,
                    "linkedid": remote.linkedid,
                    "interaction_id": remote.interaction_id,
                    "session_id": remote.session_id,
                    "conversation_id": remote.conversation_id,
                    "source_program": remote.source_program,
                    "hangup_disposition": remote.hangup_disposition,
                    "hangup_cause": remote.hangup_cause,
                    "termination_reason": remote.termination_reason,
                    "call_status": remote.call_status,
                    "disconnected_by": remote.disconnected_by,
                    "uniqueid": remote.uniqueid,
                    "answered_status": remote.answered_status,
                    "voicemail_detected": remote.voicemail_detected,
                    "vicidial_system": self.source_name,
                    "dialer_source": self.source_name,
                    "source_color": self.source_color,
                    "ftp_server": self.route.get("ftp_host") if use_ftp and self.route else None,
                    "ftp_protocol": ("ftps" if self.route.get("ftp_tls") else "ftp") if use_ftp and self.route else None,
                    "remote_path": remote_path,
                    "recording_id": remote.recording_id,
                    "campaign_id": remote.campaign_id,
                    "user_group": remote.user_group,
                    "transfer_status": remote.transfer_status,
                    "raw_disposition": remote.raw_disposition,
                    "canonical_disposition": remote.canonical_disposition,
                    "disposition_description": remote.disposition_description,
                    "disposition_resolution_status": remote.disposition_resolution_status,
                    "disposition_source_table": remote.disposition_source_table,
                    "disposition_source_call_id": remote.disposition_source_call_id,
                    "qa_disposition_eligible": remote.qa_disposition_eligible,
                    "source_table": remote.source_table,
                    "list_id": remote.list_id,
                    "source_id": remote.source_id,
                    "vendor_lead_code": remote.vendor_lead_code,
                    "campaign_name": remote.campaign_name,
                    "metadata_agent_name": remote.agent_name,
                    "agent_name": remote.agent_name,
                    "agent_correlation_status": "RESOLVED" if remote.agent_name else "PENDING",
                    "agent_correlation_method": (
                        "RECORDING_OR_VICIDIAL_ID" if remote.agent_name else None
                    ),
                    "agent_correlation_reason": (
                        "exact_source_recording_and_call" if remote.agent_name
                        else "awaiting_source_metadata"
                    ),
                    "lead_first_name": remote.lead_first_name,
                    "lead_last_name": remote.lead_last_name,
                    "customer_name": remote.customer_name,
                    "source_identity": f"{self.source_name}:{remote.lead_id}:{remote.uniqueid}",
                    "recording_identity": f"{self.source_name}:{remote.recording_id}",
                    "routing_reason": routing_reason,
                    "metadata_sync_complete": True,
                }
                parsed_filename = parse_filename(remote.filename)
                metadata["filename_loan_hint"] = parsed_filename.get("loan_hint")
                metadata["loan_hint_reliable"] = bool(parsed_filename.get("loan_hint"))
                if remote.client_metadata:
                    metadata.update(remote.client_metadata)
                if use_ftp and self.route:
                    metadata.update(resolve_source_metadata(metadata, self.route))
                script_route = select_calibration(metadata)
                metadata.update(script_route)
                log_resolution(metadata, script_route)
                duplicate = qa_conn.execute(
                    "SELECT ingestion_id, status FROM IngestedRecordings WHERE source=? AND record_id=? LIMIT 1",
                    (self.source_name, remote.recording_id),
                ).fetchone()
                if duplicate:
                    existing = qa_conn.execute(
                        "SELECT metadata_json FROM IngestedRecordings WHERE ingestion_id=?",
                        (duplicate["ingestion_id"],),
                    ).fetchone()
                    try:
                        existing_metadata = json.loads(existing["metadata_json"] or "{}")
                    except (TypeError, json.JSONDecodeError):
                        existing_metadata = {}
                    existing_metadata.update({
                        key: value for key, value in metadata.items() if value not in (None, "")
                    })
                    qa_conn.execute(
                        """UPDATE IngestedRecordings SET metadata_json=?,agent_username=COALESCE(?,agent_username),
                           lead_id=COALESCE(?,lead_id),loan_type_hint=COALESCE(?,loan_type_hint),
                           raw_disposition=COALESCE(?,raw_disposition),
                           canonical_disposition=COALESCE(?,canonical_disposition),
                           disposition_resolution_status=COALESCE(?,disposition_resolution_status),updated_at=?
                           WHERE ingestion_id=?""",
                        (json.dumps(existing_metadata), remote.agent_username, remote.lead_id,
                         metadata.get("filename_loan_hint"), remote.raw_disposition,
                         remote.canonical_disposition, remote.disposition_resolution_status,
                         utc_now(), duplicate["ingestion_id"]),
                    )
                    qa_conn.execute(
                        """UPDATE CallGroups SET group_status='accumulating',last_error=NULL,
                           ready_after=?,updated_at=? WHERE call_group_id=(
                             SELECT call_group_id FROM IngestedRecordings WHERE ingestion_id=?)
                           AND group_status='pending_script_resolution'
                           AND ?='resolved'""",
                        (utc_now(), utc_now(), duplicate["ingestion_id"],
                         script_route.get("script_resolution_status")),
                    )
                    qa_conn.commit()
                    # A previous bounded run may have observed this stable ID
                    # but reached its download limit. Resume those durable
                    # ``discovered`` rows instead of misclassifying them as
                    # completed duplicates forever.
                    if duplicate["status"] not in {"discovered", "download_failed"}:
                        stats["skipped"] += 1
                        continue
                    row = qa_conn.execute(
                        "SELECT * FROM IngestedRecordings WHERE ingestion_id=?",
                        (duplicate["ingestion_id"],),
                    ).fetchone()
                else:
                    row = observe_remote_recording(
                        qa_conn,
                        source=self.source_name,
                        remote_path=remote_path,
                        filename=remote.filename,
                        remote_size=max(remote.length_in_sec, 0),
                        remote_modified_at=modified,
                        metadata=metadata,
                    )
                disposition = normalize_disposition(
                    remote.raw_disposition or remote.transfer_status, self.source_name
                )
                qa_disposition_eligible = (
                    remote.qa_disposition_eligible
                    and disposition.resolution_status == "RESOLVED"
                    and disposition.raw_code == config.VICIDIAL_ELIGIBLE_DISPOSITION
                    and disposition.qa_eligible
                )
                if not qa_disposition_eligible:
                    excluded_status = (
                        "disposition_unresolved"
                        if disposition.resolution_status != "RESOLVED"
                        else "excluded_non_xfer"
                    )
                    update_ingestion_status(
                        qa_conn, row["ingestion_id"], excluded_status,
                        error=(
                            "Authoritative final disposition could not be resolved."
                            if excluded_status == "disposition_unresolved"
                            else "Final disposition is not eligible for QA grading."
                        ),
                    )
                    stats["disposition_excluded"] += 1
                    stats["skipped"] += 1
                    continue
                eligible = (
                    row["status"] in {"discovered", "download_failed"}
                    and row["download_attempts"] < VICIDIAL_MAX_ATTEMPTS
                    and stats["attempted"] < self.max_downloads
                )
                if not eligible:
                    stats["skipped"] += 1
                    continue

                safe_name = Path(remote.filename).name
                if not safe_name.lower().endswith(".mp3"):
                    safe_name += ".mp3"
                destination = INGEST_DIR / f"{row['ingestion_id']}-{safe_name}"
                temporary = destination.with_suffix(destination.suffix + ".part")
                stats["attempted"] += 1
                try:
                    update_ingestion_status(
                        qa_conn, row["ingestion_id"], "downloading"
                    )
                    if use_ftp:
                        size, retrieval_method, retrieval_path = self._retrieve(
                            remote, started, temporary
                        )
                    else:
                        size = self._download(remote.location, temporary)
                        retrieval_method, retrieval_path = "HTTP", remote.location
                    os.replace(temporary, destination)
                    metadata["retrieval_method"] = retrieval_method
                    metadata["remote_path"] = retrieval_path
                    update_ingestion_status(
                        qa_conn,
                        row["ingestion_id"],
                        "queued",
                        checksum=_sha256(destination),
                        local_path=str(destination),
                    )
                    # Store the actual byte size after the HTTP download.
                    qa_conn.execute(
                        "UPDATE IngestedRecordings SET remote_size=?, metadata_json=? "
                        "WHERE ingestion_id=?",
                        (size, json.dumps(metadata), row["ingestion_id"]),
                    )
                    qa_conn.commit()
                    stats["downloaded"] += 1
                except Exception as exc:
                    temporary.unlink(missing_ok=True)
                    destination.unlink(missing_ok=True)
                    update_ingestion_status(
                        qa_conn,
                        row["ingestion_id"],
                        "download_failed",
                        error=str(exc)[:1000],
                    )
                    stats["failed"] += 1
                if stats["attempted"] >= self.max_downloads:
                    break
        finally:
            try:
                if source_conn is not None:
                    source_conn.close()
            finally:
                qa_conn.close()
        return stats
