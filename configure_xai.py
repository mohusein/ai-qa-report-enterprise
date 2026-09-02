"""Interactively store xAI STT configuration without exposing the key in shell history."""
from getpass import getpass
from pathlib import Path
import os

ENV_FILE = Path(__file__).resolve().parent / ".env.destination"


def set_values(values: dict[str, str]) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    remaining = dict(values)
    output = []
    for line in lines:
        name = line.split("=", 1)[0].strip() if "=" in line else ""
        output.append(f"{name}={remaining.pop(name)}" if name in remaining else line)
    output.extend(f"{name}={value}" for name, value in remaining.items())
    ENV_FILE.write_text("\n".join(output) + "\n", encoding="utf-8")
    os.chmod(ENV_FILE, 0o600)


if __name__ == "__main__":
    key = getpass("Enter the replacement xAI API key: ").strip()
    if len(key) < 20 or any(character.isspace() for character in key):
        raise SystemExit("The API key format is invalid; no changes were made.")
    set_values({
        "TRANSCRIPTION_PROVIDER": "xai",
        "XAI_API_KEY": key,
        "XAI_STT_BASE_URL": "https://api.x.ai/v1",
        "XAI_STT_LANGUAGE": "en",
        "XAI_STT_FORMAT": "true",
        "XAI_STT_MULTICHANNEL": "false",
        "XAI_STT_TIMEOUT_SECONDS": "600",
        "XAI_STT_MAX_RETRIES": "3",
        "LOCAL_WHISPER_FALLBACK_ENABLED": "false",
    })
    print("xAI STT configuration saved to the protected environment file.")
