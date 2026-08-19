"""Incrementally pull IDR-agent recordings from Ytel's CCaaS API."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from config import (
    INGEST_DIR, YTEL_API_BASE_URL, YTEL_API_TOKEN, YTEL_HTTP_TIMEOUT_SECONDS,
    YTEL_IDR_AGENTS, YTEL_LOOKBACK_DAYS, YTEL_MAX_ATTEMPTS,
    YTEL_MAX_DOWNLOADS_PER_RUN, YTEL_SOURCE_NAME,
)
from db import get_connection, init_db, observe_remote_recording, update_ingestion_status
from ingestion.sftp_connector import sha256_file


def _first(mapping: dict, *names):
    folded = {str(key).casefold(): value for key, value in mapping.items()}
    return next((folded[name.casefold()] for name in names if folded.get(name.casefold()) not in (None, "")), None)


def _records(payload) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("payload", "data", "records", "recordings", "items", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _records(value)
            if nested:
                return nested
    return []


def _validated_records(payload, endpoint: str) -> list[dict]:
    """Reject Ytel error envelopes instead of reporting them as zero records."""
    if isinstance(payload, dict) and payload.get("status") is False:
        errors = payload.get("error") or payload.get("errors") or []
        if not isinstance(errors, list):
            errors = [errors]
        details = "; ".join(
            ": ".join(str(value) for value in (
                item.get("code"), item.get("message"), item.get("moreInfo")
            ) if value not in (None, ""))
            if isinstance(item, dict) else str(item)
            for item in errors
        ) or "Ytel returned status=false without error details"
        raise RuntimeError(f"Ytel GET {endpoint} failed: {details[:800]}")
    return _records(payload)


@dataclass(frozen=True)
class YtelRecording:
    recording_sid: str
    call_sid: str | None
    url: str
    agent_username: str
    duration: int | None
    recorded_at: datetime
    direction: str | None = None
    call_type: str | None = None
    parent_call_sid: str | None = None
    inbound_answered: bool = False
    transfer_received: bool = False
    transfer_evidence: str | None = None

    @property
    def filename(self) -> str:
        suffix = Path(urlparse(self.url).path).suffix.lower()
        if suffix not in {".mp3", ".wav", ".m4a"}:
            suffix = ".mp3"
        return f"ytel-{self.recording_sid}{suffix}"


class YtelRecordingConnector:
    def __init__(self, token: str = YTEL_API_TOKEN, idr_agents=YTEL_IDR_AGENTS):
        self.token = token.strip()
        self.idr_agents = {str(value).strip().casefold() for value in idr_agents if str(value).strip()}

    def _request(self, url: str, method: str = "GET") -> Request:
        if not self.token:
            raise RuntimeError("YTEL_API_TOKEN is not configured.")
        return Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "AI-QA-Ytel-Ingestion/1.0",
        }, method=method)

    def _open(self, url: str, method: str = "GET"):
        return urlopen(self._request(url, method), timeout=YTEL_HTTP_TIMEOUT_SECONDS)

    @staticmethod
    def _timestamp(value) -> datetime:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, timezone.utc)
        if value:
            try:
                return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    def discover_date(self, day: date) -> list[YtelRecording]:
        contexts = self.discover_call_contexts(day)
        query = urlencode({
            "startDate": day.isoformat(),
            "endDate": (day + timedelta(days=1)).isoformat(),
            "limit": max(100, YTEL_MAX_DOWNLOADS_PER_RUN * 5),
        })
        endpoint = f"{YTEL_API_BASE_URL}/api/v4/logs/recording/?{query}"
        with self._open(endpoint) as response:
            payload = json.load(response)
        discovered = []
        for item in _validated_records(payload, "/api/v4/logs/recording/"):
            call_sid = str(_first(item, "callSid", "parentCallSid") or "").strip()
            context = contexts.get(call_sid, {})
            if context.get("parent_call_sid") and not context.get("agent_username"):
                context = contexts.get(context["parent_call_sid"], context)
            agent = str(
                _first(item, "webrtcUsername", "webrtcusername", "agentUsername", "agent", "user")
                or context.get("agent_username") or ""
            ).strip()
            if not agent or agent.casefold() not in self.idr_agents:
                continue
            recording_sid = str(_first(item, "recordingSid", "recordingId", "recording_id") or "").strip()
            recording_url = str(_first(item, "recordingUrl", "url") or "").strip()
            if not recording_sid or not recording_url or urlparse(recording_url).scheme != "https":
                continue
            duration = _first(item, "duration", "recordDuration")
            discovered.append(YtelRecording(
                recording_sid=recording_sid,
                call_sid=call_sid or None,
                url=recording_url,
                agent_username=agent,
                duration=int(duration) if duration not in (None, "") else None,
                recorded_at=self._timestamp(_first(item, "recordingDate", "createdAt", "date")),
                direction=context.get("direction") or _first(item, "recordingDirection", "direction"),
                call_type=context.get("call_type"),
                parent_call_sid=context.get("parent_call_sid"),
                inbound_answered=bool(context.get("inbound_answered")),
                transfer_received=bool(context.get("transfer_received")),
                transfer_evidence=context.get("transfer_evidence"),
            ))
        return discovered

    def discover_call_contexts(self, day: date) -> dict[str, dict]:
        query = urlencode({
            "startDate": day.isoformat(),
            "endDate": (day + timedelta(days=1)).isoformat(),
            "limit": max(500, YTEL_MAX_DOWNLOADS_PER_RUN * 10),
        })
        with self._open(f"{YTEL_API_BASE_URL}/api/v4/logs/call/?{query}") as response:
            rows = _validated_records(json.load(response), "/api/v4/logs/call/")
        contexts = {}
        for row in rows:
            call_sid = str(_first(row, "callSid") or "").strip()
            if not call_sid:
                continue
            events = {
                str(_first(event, "event", "type", "name", "action") or "").casefold()
                for event in (row.get("callEvents") or []) if isinstance(event, dict)
            }
            direction = str(_first(row, "direction") or "").casefold()
            agent = str(_first(row, "webrtcUsername", "agentUsername") or "").strip()
            inbound = direction == "inbound"
            answered = inbound and "talk" in events
            # Ytel routes a transferred customer leg into the IDR queue. A queue
            # event followed by talk is the platform-level pickup evidence.
            transfer_received = answered and "queue" in events and agent.casefold() in self.idr_agents
            contexts[call_sid] = {
                "agent_username": agent or None,
                "direction": direction or None,
                "call_type": _first(row, "type"),
                "parent_call_sid": _first(row, "parentCallSid"),
                "inbound": inbound,
                "inbound_answered": answered,
                "transfer_received": transfer_received,
                "transfer_evidence": (
                    "Ytel inbound SIP leg entered queue and reached talk state."
                    if transfer_received else None
                ),
            }
        return contexts

    def sync_once(self, today: date | None = None) -> dict:
        if not self.idr_agents:
            raise RuntimeError("YTEL_IDR_AGENTS must contain the approved IDR agent usernames.")
        init_db()
        INGEST_DIR.mkdir(parents=True, exist_ok=True)
        today = today or date.today()
        stats = {"observed": 0, "downloaded": 0, "skipped": 0, "failed": 0, "errors": []}
        conn = get_connection()
        try:
            for offset in range(YTEL_LOOKBACK_DAYS):
                try:
                    recordings = self.discover_date(today - timedelta(days=offset))
                except Exception as exc:
                    stats["failed"] += 1
                    stats["errors"].append({
                        "date": (today - timedelta(days=offset)).isoformat(),
                        "error": f"{type(exc).__name__}: {str(exc)[:800]}",
                    })
                    continue
                for remote in recordings:
                    stats["observed"] += 1
                    metadata = {
                        "source_call_id": remote.call_sid or remote.recording_sid,
                        "record_id": remote.recording_sid,
                        "agent_username": remote.agent_username,
                        "call_started_at": remote.recorded_at.isoformat(),
                        "call_ended_at": (
                            remote.recorded_at + timedelta(seconds=remote.duration or 0)
                        ).isoformat(),
                        "recording_scope": "full_call",
                        "source_program": "IDR",
                        "duration_seconds": remote.duration,
                        "call_direction": remote.direction,
                        "ytel_call_type": remote.call_type,
                        "parent_call_id": remote.parent_call_sid,
                        "inbound_call": remote.direction == "inbound",
                        "inbound_answered": remote.inbound_answered,
                        "transfer_received": remote.transfer_received,
                        "transfer_evidence": remote.transfer_evidence,
                        "transfer_ext": (
                            "Received inbound IDR transfer" if remote.transfer_received else None
                        ),
                    }
                    row = observe_remote_recording(
                        conn, source=YTEL_SOURCE_NAME, remote_path=remote.url,
                        filename=remote.filename, remote_size=0,
                        remote_modified_at=int(remote.recorded_at.timestamp()), metadata=metadata,
                    )
                    eligible = (
                        row["status"] in {"discovered", "download_failed"}
                        and row["download_attempts"] < YTEL_MAX_ATTEMPTS
                        and stats["downloaded"] < YTEL_MAX_DOWNLOADS_PER_RUN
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
                        if temporary.stat().st_size == 0:
                            raise IOError("Ytel returned an empty recording.")
                        os.replace(temporary, destination)
                        update_ingestion_status(conn, row["ingestion_id"], "queued", checksum=sha256_file(destination), local_path=str(destination))
                        stats["downloaded"] += 1
                    except Exception as exc:
                        temporary.unlink(missing_ok=True)
                        destination.unlink(missing_ok=True)
                        update_ingestion_status(conn, row["ingestion_id"], "download_failed", error=str(exc)[:1000])
                        stats["failed"] += 1
        finally:
            conn.close()
        return stats
