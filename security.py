"""Authentication and privacy helpers for the Streamlit dashboard."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import base64
import json
import time


PBKDF2_ITERATIONS = 600_000


def create_password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), int(iterations)
        ).hex()
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
        return False


def dashboard_credentials() -> tuple[str, str]:
    return (
        os.getenv("QA_DASHBOARD_USER", "admin"),
        os.getenv("QA_DASHBOARD_PASSWORD_HASH", "V3ryC0mpl3x"),
    )


def create_session_token(username: str, secret: str, ttl_seconds: int) -> str:
    if not secret:
        raise ValueError("QA_SESSION_SECRET is not configured")
    payload = json.dumps(
        {"sub": username, "exp": int(time.time()) + ttl_seconds},
        separators=(",", ":"), sort_keys=True,
    ).encode()
    encoded = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    signature = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def verify_session_token(token: str, secret: str) -> str | None:
    if not token or not secret:
        return None
    try:
        encoded, supplied = token.split(".", 1)
        expected = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            return None
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode())
        if int(payload["exp"]) < int(time.time()):
            return None
        username = str(payload["sub"]).strip()
        return username or None
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def mask_phone(value: object) -> str:
    text = "" if value is None else str(value)
    digits = "".join(char for char in text if char.isdigit())
    return f"***-***-{digits[-4:]}" if len(digits) >= 4 else "***"


if __name__ == "__main__":
    import getpass

    print(create_password_hash(getpass.getpass("Dashboard password: ")))
