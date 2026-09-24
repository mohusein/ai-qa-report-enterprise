"""Secure, privacy-preserving client resolution from Boberdoo response XML."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from defusedxml import ElementTree as SafeElementTree
from defusedxml.common import DefusedXmlException


SUCCESS_STATUSES = {"MATCHED", "REPROCESSED"}
TABLE_NAME = "iconic_boberdo_api_logs"


def _text(element, name: str) -> str | None:
    child = element.find(name)
    value = " ".join((child.text or "").split()) if child is not None else ""
    return value or None


def parse_boberdoo_response(xml_value: Any) -> dict:
    """Return approved fields only; malformed or unsafe XML fails closed."""
    empty = {
        "client_name": "Unknown Client", "primary_client_name": "Unknown Client",
        "client_names": [], "partners": [], "boberdoo_response_status": None,
        "client_resolution_status": "unresolved",
    }
    if xml_value is None:
        return empty
    if isinstance(xml_value, bytes):
        payload = xml_value.lstrip()
    else:
        payload = str(xml_value).lstrip().encode("utf-8")
    if not payload:
        return empty
    try:
        root = SafeElementTree.fromstring(payload, forbid_dtd=True, forbid_entities=True,
                                          forbid_external=True)
    except (DefusedXmlException, SafeElementTree.ParseError, UnicodeError, ValueError):
        return {**empty, "client_resolution_status": "invalid_xml"}

    names: list[str] = []
    seen: set[str] = set()
    partners: list[dict] = []
    for partner in root.findall("./partners/partner"):
        company_name = _text(partner, "company_name")
        safe_partner = {
            "client_name": company_name or "Unknown Client",
            "partner_id": _text(partner, "partner_id"),
            "filter_id": _text(partner, "filter_id"),
            "filter_title": _text(partner, "filter_title"),
        }
        price = _text(partner, "price")
        if price:
            try:
                safe_partner["partner_price"] = str(Decimal(price))
            except InvalidOperation:
                pass
        partners.append(safe_partner)
        if company_name and company_name.casefold() not in seen:
            seen.add(company_name.casefold())
            names.append(company_name)

    primary = names[0] if names else "Unknown Client"
    return {
        "client_name": primary, "primary_client_name": primary,
        "client_names": names, "partners": partners,
        "boberdoo_response_status": _text(root, "status"),
        "client_resolution_status": "resolved" if names else "unresolved",
    }


def _columns(connection) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(f"SHOW COLUMNS FROM `{TABLE_NAME}`")
        return {str(row.get("Field") or row.get("field") or "") for row in cursor.fetchall()}


def resolve_boberdoo_client(connection, *, call_id: str | None, lead_id: str | None,
                            bbd_id: str | None = None, matched_pid: str | None = None) -> dict:
    """Resolve using the strongest available identity and newest successful XML."""
    try:
        columns = _columns(connection)
    except Exception:
        return parse_boberdoo_response(None)
    if "response" not in columns:
        return parse_boberdoo_response(None)
    timestamp_column = next((name for name in (
        "response_date", "created_at", "date", "timestamp", "log_date", "request_date", "datetime"
    ) if name in columns), None)
    selected = [name for name in ("response", "status", "bbd_id", "matched_pid", timestamp_column)
                if name and name in columns]
    identities = []
    if call_id and lead_id and {"call_id", "lead_id"} <= columns:
        identities.append(("call_id_and_lead_id", "`call_id`=%s AND `lead_id`=%s", (call_id, lead_id)))
    if call_id and "call_id" in columns:
        identities.append(("call_id", "`call_id`=%s", (call_id,)))
    if lead_id and "lead_id" in columns:
        identities.append(("lead_id", "`lead_id`=%s", (lead_id,)))
    alternate = []
    params = []
    for column, value in (("bbd_id", bbd_id), ("matched_pid", matched_pid)):
        if value and column in columns:
            alternate.append(f"`{column}`=%s")
            params.append(value)
    if alternate:
        identities.append(("bbd_id_or_matched_pid", " OR ".join(alternate), tuple(params)))

    for method, where, params in identities:
        order = []
        if "status" in columns:
            order.append("CASE WHEN UPPER(`status`) IN ('MATCHED','REPROCESSED') THEN 0 ELSE 1 END")
        if timestamp_column:
            order.append(f"`{timestamp_column}` DESC")
        sql = f"SELECT {', '.join(f'`{name}`' for name in selected)} FROM `{TABLE_NAME}` WHERE {where}"
        if order:
            sql += " ORDER BY " + ", ".join(order)
        sql += " LIMIT 25"
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
        except Exception:
            continue
        candidates = []
        for index, row in enumerate(rows):
            parsed = parse_boberdoo_response(row.get("response"))
            response_status = str(row.get("status") or parsed.get("boberdoo_response_status") or "")
            successful = response_status.strip().upper() in SUCCESS_STATUSES
            if parsed["client_names"]:
                candidates.append((not successful, index, row, parsed))
        if candidates:
            _, _, row, result = min(candidates, key=lambda item: (item[0], item[1]))
            resolved_at = row.get(timestamp_column) if timestamp_column else None
            return {
                **result,
                "bbd_id": str(row["bbd_id"]) if row.get("bbd_id") is not None else bbd_id,
                "matched_pid": str(row["matched_pid"]) if row.get("matched_pid") is not None else matched_pid,
                "client_resolution_timestamp": (
                    resolved_at.isoformat() if hasattr(resolved_at, "isoformat") else str(resolved_at)
                ) if resolved_at else datetime.now(timezone.utc).isoformat(),
                "client_resolution_method": method,
            }
    return parse_boberdoo_response(None)
