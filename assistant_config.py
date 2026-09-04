"""Backend-only configuration for the read-only QA Assistant."""
import os

from config import QA_MODEL


def _enabled(name: str, default: str = "true") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


QA_ASSISTANT_ENABLED = _enabled("QA_ASSISTANT_ENABLED")
QA_ASSISTANT_MODEL_ENABLED = _enabled("QA_ASSISTANT_MODEL_ENABLED")
QA_ASSISTANT_MODEL = os.getenv("QA_ASSISTANT_MODEL", QA_MODEL).strip()
QA_ASSISTANT_MAX_HISTORY = max(
    1, min(20, int(os.getenv("QA_ASSISTANT_MAX_HISTORY", "8")))
)
QA_ASSISTANT_MAX_TRANSCRIPT_CHARS = max(
    500, min(12000, int(os.getenv("QA_ASSISTANT_MAX_TRANSCRIPT_CHARS", "4000")))
)
