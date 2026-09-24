"""Validate a key via hidden input and install it without logging credentials."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request


def receive():
    key = sys.stdin.readline().strip().replace("\\_", "_")
    if not re.fullmatch(r"sk-[A-Za-z0-9_-]{20,}", key):
        print(json.dumps({"ok": False, "error": "invalid_key_format"}))
        return 1
    deployment = json.loads(subprocess.check_output(
        ["docker", "inspect", "qa-report-internal-web"]
    ))[0]
    env = dict(item.split("=", 1) for item in deployment["Config"]["Env"] if "=" in item)
    model = env.get("QA_MODEL", "gpt-5.4-mini")
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps({"model": model, "messages": [{"role": "user", "content": "Reply OK."}],
                         "max_completion_tokens": 32}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read()).get("error", {})
        except Exception:
            error = {}
        print(json.dumps({"ok": False, "status": exc.code,
                          "code": error.get("code"), "type": error.get("type"),
                          "request_id": exc.headers.get("x-request-id")}))
        return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__}))
        return 3
    target = Path("/home/itadmin/qa-report/.env.destination")
    lines = target.read_text().splitlines()
    updated, found = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == "OPENAI_API_KEY":
            if not found:
                updated.append("OPENAI_API_KEY=" + key)
                found = True
        else:
            updated.append(line)
    if not found:
        updated.append("OPENAI_API_KEY=" + key)
    descriptor, temp = tempfile.mkstemp(prefix=".openai-env-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "w") as output:
            output.write("\n".join(updated) + "\n")
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print(json.dumps({"ok": True, "configuration_updated": True,
                      "model": result.get("model"), "usage": result.get("usage")}))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--receive", action="store_true")
    args = parser.parse_args()
    if args.receive:
        raise SystemExit(receive())
    key = getpass.getpass("OpenAI key (hidden): ").strip().replace("\\_", "_")
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "itadmin@192.168.10.185",
         "python3 /home/itadmin/qa-report/scripts/install_production_openai_key.py --receive"],
        input=key + "\n", text=True, capture_output=True,
    )
    # The remote receiver emits only explicitly whitelisted, nonsecret fields.
    print(result.stdout.strip())
    if result.returncode and not result.stdout.strip():
        print(json.dumps({"ok": False, "error": "secure_transport_failed"}))
    raise SystemExit(result.returncode)
