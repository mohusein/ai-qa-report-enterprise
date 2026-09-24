"""Securely configure the QA provider without exposing the API key in history."""
from getpass import getpass
from pathlib import Path
import os


ENV_FILE = Path(__file__).resolve().parent / ".env"


def set_values(values: dict[str, str]) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    remaining = dict(values)
    output = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in remaining:
            output.append(f"{key}={remaining.pop(key)}")
        else:
            output.append(line)
    output.extend(f"{key}={value}" for key, value in remaining.items())
    ENV_FILE.write_text("\n".join(output) + "\n", encoding="utf-8")
    os.chmod(ENV_FILE, 0o600)


if __name__ == "__main__":
    key = getpass("Enter the newly rotated OpenAI API key: ").strip()
    if not key.startswith("sk-") or len(key) < 20:
        raise SystemExit("The API key format is invalid; no changes were made.")
    set_values({
        "QA_PROVIDER": "openai",
        "QA_MODEL": "gpt-5.4-mini",
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OPENAI_API_KEY": key,
    })
    print("OpenAI configuration saved securely. Restart the QA worker to apply it.")
