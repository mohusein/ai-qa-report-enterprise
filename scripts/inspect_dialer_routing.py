"""Read-only, sanitized comparison of recent VICIdial routing metadata."""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
from file_parser import parse_filename


SQL = """
SELECT calls.campaign_id, leads.list_id, calls.lead_id, calls.user,
       calls.uniqueid AS vicidial_id, calls.status,
       recordings.recording_id, recordings.filename,
       leads.vendor_lead_code, leads.source_id
FROM vicidial_log AS calls
LEFT JOIN recording_log AS recordings ON recordings.vicidial_id=calls.uniqueid
LEFT JOIN vicidial_list AS leads ON leads.lead_id=calls.lead_id
WHERE UPPER(TRIM(calls.status)) IN ('XFER','XFERNA','HH')
  AND calls.call_date >= DATE_SUB(NOW(), INTERVAL 7 DAY)
  AND recordings.recording_id IS NOT NULL
ORDER BY calls.call_date DESC
LIMIT 20
"""


def _tail(value, length: int) -> str | None:
    value = str(value or "")
    return f"…{value[-length:]}" if value else None


def inspect() -> dict:
    import pymysql

    output = {}
    for color in ("green", "red", "blue"):
        route = config.VICIDIAL_SOURCE_ROUTES[color]
        connection = pymysql.connect(
            host=route["db_host"], port=route["db_port"], user=route["db_user"],
            password=route["db_password"], database=route["db_name"],
            connect_timeout=10, read_timeout=60,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with connection.cursor() as cursor:
                cursor.execute(SQL)
                rows = cursor.fetchall()
        finally:
            connection.close()
        output[color] = [{
            "source": f"vicidial_{color}",
            "recording_id": _tail(row.get("recording_id"), 6),
            "campaign_id": row.get("campaign_id"),
            "list_id": str(row["list_id"]) if row.get("list_id") is not None else None,
            "lead_id": _tail(row.get("lead_id"), 6),
            "vicidial_id": _tail(row.get("vicidial_id"), 8),
            "user": row.get("user"),
            "filename_id": _tail(row.get("recording_id"), 6),
            "filename_loan_hint": parse_filename(str(row.get("filename") or "")).get("loan_hint"),
            "disposition": row.get("status"),
            "vendor_lead_code": row.get("vendor_lead_code"),
            "source_id": row.get("source_id"),
        } for row in rows]
    return output


if __name__ == "__main__":
    print(json.dumps(inspect(), default=str))
