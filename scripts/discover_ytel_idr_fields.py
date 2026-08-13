"""Read-only inspection of Ytel records associated with one IDR Lead ID."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

LEAD_KEYS = {"leadid", "lead_id"}
ENDPOINTS = {
    "call_log": "/api/v4/logs/call/",
    "recording_log": "/api/v4/logs/recording/",
}


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def redact(value, key: str = ""):
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item, key) for item in value]
    if value is None or isinstance(value, bool):
        return value
    # Discovery needs response structure and field names, not production values.
    # Redact every scalar to protect unknown custom fields as well as known PII.
    return f"[REDACTED:{_fingerprint(str(value))}]"


def field_paths(value, prefix: str = "$") -> list[str]:
    paths = []
    if isinstance(value, dict):
        for key, child in value.items():
            paths.extend(field_paths(child, f"{prefix}.{key}"))
    elif isinstance(value, list):
        for child in value[:3]:
            paths.extend(field_paths(child, f"{prefix}[]"))
    else:
        paths.append(prefix)
    return sorted(set(paths))


def records(value) -> list[dict]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        for key in ("payload", "data", "records", "recordings", "items", "results"):
            found = records(value.get(key))
            if found:
                return found
    return []


def _key_values(value, wanted):
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold() in wanted:
                yield child
            yield from _key_values(child, wanted)
    elif isinstance(value, list):
        for child in value:
            yield from _key_values(child, wanted)


def response_contains_lead(payload, lead_id: str) -> bool:
    return any(str(value).strip() == lead_id for value in _key_values(payload, LEAD_KEYS))


class ReadOnlyYtelClient:
    def __init__(self, base_url: str, token: str, timeout: float):
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("YTEL_API_BASE_URL must be an HTTPS origin.")
        if not token.strip():
            raise ValueError("YTEL_API_TOKEN is not configured.")
        self.base_url, self.token, self.timeout = base_url.rstrip("/") + "/", token.strip(), timeout

    def get(self, path: str, query: dict[str, str]):
        url = urljoin(self.base_url, path.lstrip("/")) + "?" + urlencode(query)
        request = Request(url, method="GET", headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/json",
            "User-Agent": "AI-QA-Ytel-Read-Only-Discovery/1.0",
        })
        with urlopen(request, timeout=self.timeout) as response:
            return response.status, json.load(response)


def mapping_rows(payloads):
    requested = {
        "Lead ID": ("leadId", "lead_id"),
        "Program Code": ("programCode", "program_code", "campaign", "list_id", "listId", "source_id", "sourceId"),
        "Client": ("client", "clientName", "client_name"),
        "Payout Code": ("payoutCode", "payout_code"),
        "Recording ID": ("recordingSid", "recordingId", "recording_id"),
        "Recording filename": ("recordingFilename", "recording_filename", "filename"),
        "Call ID": ("callSid", "callId", "call_id"),
        "Campaign": ("campaign", "campaignId", "campaign_id"),
        "List ID": ("listId", "list_id"),
        "Agent": ("webrtcUsername", "agentUsername", "agent", "user"),
        "Phone number": ("phoneNumber", "phone_number", "from", "to"),
        "Call timestamp": ("callDate", "call_date", "createdAt", "recordingDate", "startTime"),
    }
    rows = []
    for label, aliases in requested.items():
        matches = [(endpoint, path) for endpoint, payload in payloads.items()
                   for path in field_paths(payload) if path.rsplit(".", 1)[-1] in aliases]
        if matches:
            endpoints = ", ".join(sorted({name for name, _ in matches}))
            paths = "<br>".join(f"`{path}`" for _, path in sorted(set(matches)))
            rows.append((label, endpoints, paths, "Present; confirm against Lead ID"))
        else:
            rows.append((label, "—", "—", "No"))
    return rows


def write_report(output_dir, lead_ref, results, payloads):
    lines = ["# Ytel IDR field discovery (redacted)", "",
             f"Generated: {datetime.now(timezone.utc).isoformat()}",
             f"Lead reference: `{lead_ref}` (one-way SHA-256 prefix)", "",
             "Authentication: `Authorization: Bearer <YTEL_API_TOKEN>`.", "",
             "All application requests used HTTP GET. No Ytel records were modified.", "",
             "## Endpoint results", ""]
    for name, result in results.items():
        lines.append(f"- `{name}`: `GET {result['endpoint']}` — {result['result']}")
    lines += ["", "## Candidate field inventory", "",
              "| Required value | Ytel endpoint | Ytel response field | Available? |",
              "| --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(row) + " |" for row in mapping_rows(payloads)]
    lines += ["", "## Important limitation", "",
              "Presence is not a confirmed mapping unless the response contains the requested Lead ID.",
              "Detailed lead/custom-list fields may require the tenant-specific Contact Center Non-Agent API and separate API-user credentials; this script does not read or infer them."]
    (output_dir / "mapping.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only Ytel field discovery for one IDR Lead ID.")
    parser.add_argument("--lead-id", required=True)
    parser.add_argument("--output-dir", default="artifacts/ytel_discovery")
    parser.add_argument("--timeout", type=float, default=float(os.getenv("YTEL_HTTP_TIMEOUT_SECONDS", "30")))
    args = parser.parse_args(argv)
    lead_id = args.lead_id.strip()
    if not re.fullmatch(r"[0-9]{1,20}", lead_id):
        parser.error("--lead-id must contain 1-20 digits")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    client = ReadOnlyYtelClient(os.getenv("YTEL_API_BASE_URL", "https://api.ytel.com"),
                                os.getenv("YTEL_API_TOKEN", ""), max(1, min(args.timeout, 120)))
    results, payloads, samples = {}, {}, {}
    for name, endpoint in ENDPOINTS.items():
        result = {"endpoint": endpoint, "method": "GET"}
        try:
            status, payload = client.get(endpoint, {"leadId": lead_id, "limit": "100"})
            payloads[name], samples[name] = payload, redact(payload)
            result["result"] = (f"HTTP {status}; records={len(records(payload))}; "
                                f"lead_id_match={str(response_contains_lead(payload, lead_id)).lower()}")
        except HTTPError as exc:
            result["result"] = f"HTTP {exc.code}; permission_or_endpoint_error"
        except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            result["result"] = f"request_failed; {type(exc).__name__}"
        results[name] = result
    envelope = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "lead_reference": _fingerprint(lead_id), "authentication": "Bearer token (redacted)",
                "results": results, "responses": samples}
    (output_dir / "redacted_sample.json").write_text(json.dumps(envelope, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_report(output_dir, _fingerprint(lead_id), results, payloads)
    print(f"Discovery complete. Redacted outputs written to {output_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        raise SystemExit(2)
