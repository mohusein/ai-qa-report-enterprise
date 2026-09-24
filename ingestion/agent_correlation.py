"""Deterministic, source-scoped VICIdial agent correlation and repair."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import json
import logging
import re

from db import get_connection, init_db, utc_now
from file_parser import parse_filename
from ingestion.vicidial_connector import VicidialRecordingConnector, source_route


logger = logging.getLogger(__name__)
PHONE_WINDOW_SECONDS = 300
ACTIVE_SOURCES = {f"vicidial_{color}": color for color in ("red", "green", "blue")}
_PHONE = re.compile(r"\D")


@dataclass(frozen=True)
class AgentCorrelation:
    status: str
    method: str | None = None
    username: str | None = None
    full_name: str | None = None
    team: str | None = None
    campaign_id: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _clean(value) -> str | None:
    value = " ".join(str(value or "").split())
    return value or None


def _valid_username(value) -> str | None:
    value = _clean(value)
    if not value or value.isdigit() or len(_PHONE.sub("", value)) >= 7:
        return None
    return value


def _user_record(connection, username: str | None):
    username = _valid_username(username)
    if not username:
        return None
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT user, full_name, user_group FROM vicidial_users WHERE user=%s LIMIT 2",
            (username,),
        )
        rows = cursor.fetchall()
    if len(rows) != 1 or not _clean(rows[0].get("full_name")):
        return None
    return rows[0]


def _result(connection, row: dict | None, method: str, reason: str):
    if not row:
        return None
    user = _user_record(connection, row.get("user"))
    if not user:
        return None
    return AgentCorrelation(
        status="RESOLVED", method=method, username=_clean(user.get("user")),
        full_name=_clean(user.get("full_name")),
        team=_clean(row.get("user_group") or user.get("user_group")),
        campaign_id=_clean(row.get("campaign_id")), reason=reason,
    )


def _exact_call(connection, call_id: str | None, lead_id: str | None):
    if not call_id:
        return None
    for table, date_column, call_column in (
        ("vicidial_closer_log", "call_date", "closecallid"),
        ("vicidial_log", "call_date", "uniqueid"),
        ("vicidial_agent_log", "event_time", "uniqueid"),
    ):
        sql = (
            f"SELECT user,user_group,campaign_id,lead_id,{date_column} AS call_time "
            f"FROM {table} WHERE {call_column}=%s"
        )
        params: list = [call_id]
        if lead_id:
            sql += " AND lead_id=%s"
            params.append(lead_id)
        sql += f" ORDER BY {date_column} DESC LIMIT 2"
        with connection.cursor() as cursor:
            cursor.execute(sql, tuple(params))
            rows = cursor.fetchall()
        if len(rows) == 1:
            return rows[0]
    return None


def _lead_near_time(connection, lead_id: str | None, started: datetime | None):
    if not lead_id or not started:
        return None
    before = started - timedelta(seconds=PHONE_WINDOW_SECONDS)
    after = started + timedelta(seconds=PHONE_WINDOW_SECONDS)
    candidates = []
    for table, date_column in (
        ("vicidial_closer_log", "call_date"),
        ("vicidial_log", "call_date"),
        ("vicidial_agent_log", "event_time"),
    ):
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT user,user_group,campaign_id,lead_id,{date_column} AS call_time "
                f"FROM {table} WHERE lead_id=%s AND {date_column} BETWEEN %s AND %s "
                f"ORDER BY {date_column} DESC LIMIT 5",
                (lead_id, before, after),
            )
            candidates.extend(cursor.fetchall())
    candidates.sort(key=lambda row: abs((row["call_time"] - started.replace(tzinfo=None)).total_seconds()))
    return candidates[0] if candidates else None


def resolve_agent(connection, *, source: str, record_id: str | None,
                  source_call_id: str | None, lead_id: str | None,
                  username: str | None, phone: str | None,
                  started: datetime | None, filename: str | None) -> AgentCorrelation:
    """Resolve an agent using the documented priority, always within one source DB."""
    if source not in ACTIVE_SOURCES:
        return AgentCorrelation("PENDING", reason="unsupported_source")

    recording = None
    if record_id or source_call_id:
        clauses, params = [], []
        if record_id:
            clauses.append("recording_id=%s")
            params.append(record_id)
        if source_call_id:
            clauses.append("vicidial_id=%s")
            params.append(source_call_id)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT recording_id,vicidial_id,lead_id,user,start_time FROM recording_log WHERE "
                + " OR ".join(clauses) + " ORDER BY start_time DESC LIMIT 2",
                tuple(params),
            )
            rows = cursor.fetchall()
        if len(rows) == 1:
            recording = rows[0]
            call = _exact_call(
                connection, str(recording.get("vicidial_id") or source_call_id or ""),
                str(lead_id or recording.get("lead_id") or "") or None,
            )
            resolved = _result(connection, call, "RECORDING_OR_VICIDIAL_ID", "exact_source_recording_and_call")
            if resolved:
                return resolved

    call = _lead_near_time(connection, lead_id, started)
    resolved = _result(connection, call, "LEAD_ID_SOURCE", "source_scoped_lead_and_narrow_timestamp")
    if resolved:
        return resolved

    user = _user_record(connection, username)
    if user:
        return AgentCorrelation(
            "RESOLVED", "SOURCE_USER", _clean(user.get("user")),
            _clean(user.get("full_name")), _clean(user.get("user_group")), None,
            "exact_user_within_source",
        )

    digits = _PHONE.sub("", str(phone or ""))
    if len(digits) >= 7 and started:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT lead_id FROM vicidial_list WHERE phone_number IN (%s,%s) LIMIT 3",
                (digits, digits[-10:]),
            )
            leads = cursor.fetchall()
        if len(leads) == 1:
            call = _lead_near_time(connection, str(leads[0]["lead_id"]), started)
            resolved = _result(connection, call, "PHONE_TIMESTAMP_SOURCE", "source_scoped_phone_and_five_minute_window")
            if resolved:
                return resolved

    parsed_user = _valid_username(parse_filename(filename or "").get("agent_username"))
    user = _user_record(connection, parsed_user)
    if user:
        return AgentCorrelation(
            "RESOLVED", "FILENAME_SOURCE_USER", _clean(user.get("user")),
            _clean(user.get("full_name")), _clean(user.get("user_group")), None,
            "source_scoped_filename_fallback",
        )
    return AgentCorrelation("PENDING", reason="no_unique_source_scoped_match")


def _parse_time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        return parsed.replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def repair_agent_correlations(*, limit: int = 50, since: str = "2026-08-27") -> dict:
    """Idempotently repair agent fields without modifying scores or results."""
    init_db()
    qa = get_connection()
    rows = qa.execute(
        """SELECT DISTINCT r.ingestion_id,r.source,r.record_id,r.source_call_id,r.lead_id,
                  r.agent_username,r.lead_phone,r.call_started_at,r.filename,r.metadata_json,
                  r.call_group_id,e.evaluation_id,e.agent_name,
                  CASE WHEN e.evaluation_id IS NOT NULL THEN 0 ELSE 1 END AS evaluation_priority
           FROM IngestedRecordings r LEFT JOIN CallEvaluations e ON e.call_group_id=r.call_group_id
           WHERE substr(COALESCE(r.call_started_at,''),1,10)>=?
             AND (e.evaluation_id IS NULL OR e.agent_name IS NULL OR trim(e.agent_name)=''
                  OR lower(e.agent_name) LIKE 'unknown%%'
                  OR COALESCE(r.agent_correlation_status,'PENDING')!='RESOLVED')
           ORDER BY evaluation_priority,r.call_started_at,r.ingestion_id LIMIT ?""",
        (since, limit),
    ).fetchall()
    connections = {}
    stats = {"inspected": len(rows), "resolved": 0, "pending": 0, "unchanged": 0, "errors": 0}
    try:
        for row in rows:
            source = row["source"]
            color = ACTIVE_SOURCES.get(source)
            try:
                connection = connections.get(source)
                if connection is None:
                    connection = VicidialRecordingConnector(color, source_route(color)).connect_source()
                    connections[source] = connection
                result = resolve_agent(
                    connection, source=source, record_id=row["record_id"],
                    source_call_id=row["source_call_id"], lead_id=row["lead_id"],
                    username=row["agent_username"], phone=row["lead_phone"],
                    started=_parse_time(row["call_started_at"]), filename=row["filename"],
                )
                metadata = json.loads(row["metadata_json"] or "{}")
                now = utc_now()
                metadata.update({
                    "agent_correlation_status": result.status,
                    "agent_correlation_method": result.method,
                    "agent_correlation_reason": result.reason,
                })
                if result.status == "RESOLVED":
                    metadata.update({
                        "agent_username": result.username,
                        "metadata_agent_name": result.full_name,
                        "agent_name": result.full_name,
                        "user_group": result.team or metadata.get("user_group"),
                        "campaign_id": result.campaign_id or metadata.get("campaign_id"),
                    })
                qa.execute(
                    """UPDATE IngestedRecordings SET agent_username=?,metadata_json=?,
                       agent_correlation_status=?,agent_correlation_method=?,
                       agent_correlation_reason=?,agent_correlated_at=?,updated_at=?
                       WHERE ingestion_id=?""",
                    (result.username or row["agent_username"], json.dumps(metadata), result.status,
                     result.method, result.reason, now if result.status == "RESOLVED" else None,
                     now, row["ingestion_id"]),
                )
                if row["evaluation_id"]:
                    qa.execute(
                        """INSERT INTO AgentCorrelationAudit
                           (ingestion_id,evaluation_id,source,previous_agent_name,new_agent_name,
                            correlation_status,correlation_method,correlation_reason,created_at)
                           VALUES (?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(ingestion_id,correlation_status,new_agent_name) DO NOTHING""",
                        (row["ingestion_id"], row["evaluation_id"], source, row["agent_name"],
                         result.full_name, result.status, result.method, result.reason, now),
                    )
                    qa.execute(
                        """UPDATE CallEvaluations SET agent_name=CASE WHEN ?='RESOLVED' THEN ? ELSE agent_name END,
                           agent_correlation_status=?,agent_correlation_method=?,
                           agent_correlation_reason=?,agent_correlated_at=? WHERE evaluation_id=?""",
                        (result.status, result.full_name, result.status, result.method, result.reason,
                         now if result.status == "RESOLVED" else None, row["evaluation_id"]),
                    )
                qa.commit()
                stats["resolved" if result.status == "RESOLVED" else "pending"] += 1
                logger.info(json.dumps({
                    "event": "agent_correlation", "source": source,
                    "ingestion_id": row["ingestion_id"], "status": result.status,
                    "method": result.method, "reason": result.reason,
                }))
            except Exception as exc:
                qa.rollback()
                stats["errors"] += 1
                logger.warning(json.dumps({
                    "event": "agent_correlation", "source": source,
                    "ingestion_id": row["ingestion_id"], "status": "PENDING",
                    "reason": f"{type(exc).__name__}: source_lookup_failed",
                }))
    finally:
        for connection in connections.values():
            connection.close()
        qa.close()
    return stats
