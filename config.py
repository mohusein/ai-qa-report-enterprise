"""
Central configuration for the QA Report system.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Load local development settings while preserving variables supplied by the
# shell, systemd, containers, or another production environment.
load_dotenv(BASE_DIR / ".env", override=False)

# --- API Keys ---
# Environment variables are preferred in production. The ignored key file is a
# backwards-compatible local-development fallback.
DEEPGRAM_KEY_FILE = BASE_DIR / "deepgram_key.txt"
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY", "")

# --- Speech-to-text provider ---
# GPT-4o transcription is the default; deployments can override it with an
# environment variable without changing the worker contract.
TRANSCRIPTION_PROVIDER = os.getenv("TRANSCRIPTION_PROVIDER", "openai").strip().lower()
TRANSCRIPTION_MODEL = os.getenv("TRANSCRIPTION_MODEL", "gpt-4o-transcribe").strip()
TRANSCRIPTION_FALLBACK_PROVIDER = os.getenv(
    "TRANSCRIPTION_FALLBACK_PROVIDER", "deepgram"
).strip().lower()
ENABLE_TRANSCRIPTION_FALLBACK = os.getenv(
    "ENABLE_TRANSCRIPTION_FALLBACK", "false"
).strip().lower() in {"1", "true", "yes", "on"}
TRANSCRIPTION_LANGUAGE = os.getenv("TRANSCRIPTION_LANGUAGE", "en").strip()
TRANSCRIPTION_PROMPT = os.getenv(
    "TRANSCRIPTION_PROMPT",
    "America's Resource Center, US Home Advisors, Magnolia Bank, VA, FHA, "
    "Conventional, debt relief, equity disbursement, federal tax debt",
).strip()
LOCAL_WHISPER_MODEL = os.getenv("LOCAL_WHISPER_MODEL", "small.en").strip()
LOCAL_WHISPER_DEVICE = os.getenv("LOCAL_WHISPER_DEVICE", "cpu").strip().lower()
LOCAL_WHISPER_COMPUTE_TYPE = os.getenv("LOCAL_WHISPER_COMPUTE_TYPE", "int8").strip()
LOCAL_WHISPER_CPU_THREADS = max(0, int(os.getenv("LOCAL_WHISPER_CPU_THREADS", "4")))
LOCAL_WHISPER_MODEL_DIR = os.getenv("LOCAL_WHISPER_MODEL_DIR", "/models/faster-whisper")
WHISPER_API_URL = os.getenv("WHISPER_API_URL", "").rstrip("/")
WHISPER_API_KEY = os.getenv("WHISPER_API_KEY", "")
WHISPER_TIMEOUT = max(5.0, float(os.getenv("WHISPER_TIMEOUT", "1800")))
WHISPER_RETRY_SECONDS = max(5, int(os.getenv("WHISPER_RETRY_SECONDS", "60")))

QA_PROVIDER = os.getenv("QA_PROVIDER", "ollama").strip().lower()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
QA_MODEL = os.getenv(
    "QA_MODEL", "gpt-5.4-mini" if QA_PROVIDER == "openai" else "llama3.2"
)
_DEFAULT_QA_MAX_TRANSCRIPT_CHARS = "160000" if QA_PROVIDER == "openai" else "60000"
QA_MAX_TRANSCRIPT_CHARS = max(
    10000,
    min(200000, int(os.getenv("QA_MAX_TRANSCRIPT_CHARS", _DEFAULT_QA_MAX_TRANSCRIPT_CHARS))),
)
ENABLE_NON_IDR_SCRIPT_CLASSIFICATION = os.getenv(
    "ENABLE_NON_IDR_SCRIPT_CLASSIFICATION", "false"
).strip().lower() in {"1", "true", "yes", "on"}
NON_IDR_SCRIPT_CLASSIFICATION_MODE = os.getenv(
    "NON_IDR_SCRIPT_CLASSIFICATION_MODE", "shadow"
).strip().lower()
MINIMUM_GRADABLE_SCRIPT_STEPS = {
    "DEBT": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_DEBT", "3"))),
    "VA": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_VA", "3"))),
    "MAGVA": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_MAGVA", "3"))),
}
LOCAL_AI_BASE_URL = os.getenv("LOCAL_AI_BASE_URL", "http://localhost:11434/v1")

def load_key(path: Path) -> str:
    if path == DEEPGRAM_KEY_FILE and DEEPGRAM_API_KEY:
        return DEEPGRAM_API_KEY
    if not path.exists():
        raise FileNotFoundError(
            f"API key file not found: {path}\n"
            f"Create the file and paste your key inside it."
        )
    return path.read_text().strip()

# --- SQLite Database (no installation needed) ---
DB_PATH = BASE_DIR / "qa_reports.db"
DATABASE_URL = os.getenv("DATABASE_URL", "")

# --- Paths ---
TRANSCRIPT_DIR = BASE_DIR / "output"   # folder with .txt transcript files
INGEST_DIR = Path(os.getenv("INGEST_DIR", BASE_DIR / "ingested_audio"))

# --- SFTP recording ingestion ---
SFTP_SOURCE_NAME = os.getenv("SFTP_SOURCE_NAME", "primary_recording_server")
SFTP_HOST = os.getenv("SFTP_HOST", "")
SFTP_PORT = int(os.getenv("SFTP_PORT", "22"))
SFTP_USERNAME = os.getenv("SFTP_USERNAME", "")
SFTP_PRIVATE_KEY_FILE = os.getenv("SFTP_PRIVATE_KEY_FILE", "")
SFTP_KNOWN_HOSTS_FILE = os.getenv("SFTP_KNOWN_HOSTS_FILE", "")
SFTP_ROOT = os.getenv("SFTP_ROOT", "/home/archive")
SFTP_SOURCE_TIMEZONE = os.getenv("SFTP_SOURCE_TIMEZONE", "UTC")
SFTP_LOOKBACK_DAYS = int(os.getenv("SFTP_LOOKBACK_DAYS", "2"))
SFTP_MIN_FILE_AGE_SECONDS = int(os.getenv("SFTP_MIN_FILE_AGE_SECONDS", "120"))
SFTP_MAX_DOWNLOADS_PER_RUN = int(os.getenv("SFTP_MAX_DOWNLOADS_PER_RUN", "100"))
SFTP_MAX_ATTEMPTS = int(os.getenv("SFTP_MAX_ATTEMPTS", "3"))
# --- HTTP recording archive ingestion ---
HTTP_ARCHIVE_SOURCE_NAME = os.getenv("HTTP_ARCHIVE_SOURCE_NAME", "archive_192_168_9_29")
HTTP_ARCHIVE_BASE_URL = os.getenv(
    "HTTP_ARCHIVE_BASE_URL", "http://192.168.9.29/archive"
).rstrip("/")
HTTP_ARCHIVE_USERNAME = os.getenv("HTTP_ARCHIVE_USERNAME", "")
HTTP_ARCHIVE_PASSWORD = os.getenv("HTTP_ARCHIVE_PASSWORD", "")
HTTP_ARCHIVE_LOOKBACK_DAYS = int(os.getenv("HTTP_ARCHIVE_LOOKBACK_DAYS", "2"))
HTTP_ARCHIVE_MAX_DOWNLOADS_PER_RUN = int(
    os.getenv("HTTP_ARCHIVE_MAX_DOWNLOADS_PER_RUN", "100")
)
HTTP_ARCHIVE_TIMEOUT_SECONDS = int(os.getenv("HTTP_ARCHIVE_TIMEOUT_SECONDS", "30"))

# --- RGBY source recording server information ---
GREEN_SFTP_SERVER = os.getenv("GREEN_sftp_server", "")
GREEN_SFTP_PORT = int(os.getenv("GREEN_sftp_port", "22"))
GREEN_SFTP_NAME = os.getenv("GREEN_sftp_name", "")
GREEN_SFTP_USER = os.getenv("GREEN_sftp_user", "")
GREEN_SFTP_PASSWORD = os.getenv("GREEN_sftp_password", "")

BLUE_SFTP_SERVER = os.getenv("BLUE_sftp_server", "")
BLUE_SFTP_PORT = int(os.getenv("BLUE_sftp_port", "22"))
BLUE_SFTP_NAME = os.getenv("BLUE_sftp_name", "")
BLUE_SFTP_USER = os.getenv("BLUE_sftp_user", "")
BLUE_SFTP_PASSWORD = os.getenv("BLUE_sftp_password", "")

RED_SFTP_SERVER = os.getenv("RED_sftp_server", "")
RED_SFTP_PORT = int(os.getenv("RED_sftp_port", "22"))
RED_SFTP_NAME = os.getenv("RED_sftp_name", "")
RED_SFTP_USER = os.getenv("RED_sftp_user", "")
RED_SFTP_PASSWORD = os.getenv("RED_sftp_password", "")

# --- VICIdial database recording ingestion ---
VICIDIAL_SFTP_SERVER = os.getenv("VICIDIAL_sftp_server", "")
VICIDIAL_SFTP_PORT = int(os.getenv("VICIDIAL_sftp_port", "3306"))
VICIDIAL_SFTP_NAME = os.getenv("VICIDIAL_sftp_name", "asterisk")
VICIDIAL_SFTP_USER = os.getenv("VICIDIAL_sftp_user", "")
VICIDIAL_SFTP_PASSWORD = os.getenv("VICIDIAL_sftp_password", "")
VICIDIAL_DB_CONNECT_TIMEOUT = int(os.getenv("VICIDIAL_DB_CONNECT_TIMEOUT", "10"))
VICIDIAL_SOURCE_TIMEZONE = os.getenv("VICIDIAL_SOURCE_TIMEZONE", "UTC")
VICIDIAL_SOURCE_NAME = os.getenv("VICIDIAL_SOURCE_NAME", "vicidial_recording_log")
VICIDIAL_LOOKBACK_DAYS = int(os.getenv("VICIDIAL_LOOKBACK_DAYS", "2"))
VICIDIAL_MAX_DOWNLOADS_PER_RUN = int(
    os.getenv("VICIDIAL_MAX_DOWNLOADS_PER_RUN", "100")
)
VICIDIAL_MAX_ATTEMPTS = int(os.getenv("VICIDIAL_MAX_ATTEMPTS", "3"))
VICIDIAL_RECORDING_BASE_URL = os.getenv(
    "VICIDIAL_RECORDING_BASE_URL", "http://192.168.9.29/archive/"
)
VICIDIAL_HTTP_TIMEOUT = int(os.getenv("VICIDIAL_HTTP_TIMEOUT", "60"))
# Source-schema mappings. Optional fields may be left blank; grouping then
# falls back safely instead of assuming that a call-leg ID is a conversation.
VICIDIAL_RECORDING_TABLE = os.getenv("VICIDIAL_RECORDING_TABLE", "recording_log")
VICIDIAL_COL_RECORDING_ID = os.getenv("VICIDIAL_COL_RECORDING_ID", "recording_id")
VICIDIAL_COL_FILENAME = os.getenv("VICIDIAL_COL_FILENAME", "filename")
VICIDIAL_COL_LOCATION = os.getenv("VICIDIAL_COL_LOCATION", "location")
VICIDIAL_COL_START_TIME = os.getenv("VICIDIAL_COL_START_TIME", "start_time")
VICIDIAL_COL_END_TIME = os.getenv("VICIDIAL_COL_END_TIME", "")
VICIDIAL_COL_DURATION = os.getenv("VICIDIAL_COL_DURATION", "length_in_sec")
VICIDIAL_COL_LEAD_ID = os.getenv("VICIDIAL_COL_LEAD_ID", "lead_id")
VICIDIAL_COL_AGENT = os.getenv("VICIDIAL_COL_AGENT", "user")
VICIDIAL_COL_CALL_ID = os.getenv("VICIDIAL_COL_CALL_ID", "vicidial_id")
VICIDIAL_COL_CALLER_PHONE = os.getenv("VICIDIAL_COL_CALLER_PHONE", "")
VICIDIAL_COL_LINKEDID = os.getenv("VICIDIAL_COL_LINKEDID", "")
VICIDIAL_COL_INTERACTION_ID = os.getenv("VICIDIAL_COL_INTERACTION_ID", "")
VICIDIAL_COL_SESSION_ID = os.getenv("VICIDIAL_COL_SESSION_ID", "")
VICIDIAL_COL_CONVERSATION_ID = os.getenv("VICIDIAL_COL_CONVERSATION_ID", "")
VICIDIAL_COL_PROGRAM = os.getenv("VICIDIAL_COL_PROGRAM", "")
VICIDIAL_COL_HANGUP_DISPOSITION = os.getenv("VICIDIAL_COL_HANGUP_DISPOSITION", "")
VICIDIAL_COL_HANGUP_CAUSE = os.getenv("VICIDIAL_COL_HANGUP_CAUSE", "")
VICIDIAL_COL_TERMINATION_REASON = os.getenv("VICIDIAL_COL_TERMINATION_REASON", "")
VICIDIAL_COL_CALL_STATUS = os.getenv("VICIDIAL_COL_CALL_STATUS", "")
VICIDIAL_COL_DISCONNECTED_BY = os.getenv("VICIDIAL_COL_DISCONNECTED_BY", "")
VICIDIAL_COL_ANSWERED_STATUS = os.getenv("VICIDIAL_COL_ANSWERED_STATUS", "")
VICIDIAL_COL_VOICEMAIL_DETECTED = os.getenv("VICIDIAL_COL_VOICEMAIL_DETECTED", "")
VICIDIAL_COL_UNIQUEID = os.getenv("VICIDIAL_COL_UNIQUEID", "")
INGESTION_WORKER_BATCH_SIZE = int(os.getenv("INGESTION_WORKER_BATCH_SIZE", "10"))
INGESTION_WORKER_MAX_ATTEMPTS = int(os.getenv("INGESTION_WORKER_MAX_ATTEMPTS", "3"))
INGESTION_WORKER_STALE_MINUTES = int(os.getenv("INGESTION_WORKER_STALE_MINUTES", "30"))
INGESTION_WORKER_POLL_SECONDS = int(os.getenv("INGESTION_WORKER_POLL_SECONDS", "5"))
INGESTION_WORKER_CONCURRENCY = max(
    1, int(os.getenv("INGESTION_WORKER_CONCURRENCY", "3"))
)
CALL_GROUP_GAP_MINUTES = max(0, int(os.getenv("CALL_GROUP_GAP_MINUTES", "5")))
CALL_GROUP_QUIET_MINUTES = max(0, int(os.getenv("CALL_GROUP_QUIET_MINUTES", "5")))
LOCAL_AUDIO_RETENTION_DAYS = int(os.getenv("LOCAL_AUDIO_RETENTION_DAYS", "7"))
FAILED_AUDIO_RETENTION_DAYS = int(os.getenv("FAILED_AUDIO_RETENTION_DAYS", "14"))
API_KEY = os.getenv("QA_API_KEY", "")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").rstrip("/")
QA_SESSION_SECRET = os.getenv("QA_SESSION_SECRET", "")
QA_SESSION_TTL_SECONDS = max(300, int(os.getenv("QA_SESSION_TTL_SECONDS", "28800")))
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "1024")))


# --- Ytel CCaaS recording ingestion ---
ENABLE_YTEL_INGESTION = os.getenv(
    "ENABLE_YTEL_INGESTION", "false"
).strip().lower() in {"1", "true", "yes", "on"}

YTEL_API_BASE_URL = os.getenv(
    "YTEL_API_BASE_URL", "https://api.ytel.com"
).rstrip("/")

YTEL_API_TOKEN = os.getenv("YTEL_API_TOKEN", "")

YTEL_IDR_AGENTS = [
    agent.strip()
    for agent in os.getenv("YTEL_IDR_AGENTS", "").split(",")
    if agent.strip()
]

YTEL_SOURCE_NAME = os.getenv(
    "YTEL_SOURCE_NAME", "ytel_ccaas_recordings"
)

YTEL_LOOKBACK_DAYS = int(
    os.getenv("YTEL_LOOKBACK_DAYS", "2")
)

YTEL_MAX_DOWNLOADS_PER_RUN = int(
    os.getenv("YTEL_MAX_DOWNLOADS_PER_RUN", "100")
)

YTEL_MAX_ATTEMPTS = int(
    os.getenv("YTEL_MAX_ATTEMPTS", "3")
)

YTEL_HTTP_TIMEOUT_SECONDS = int(
    os.getenv("YTEL_HTTP_TIMEOUT_SECONDS", "60")
)

YTEL_SYNC_INTERVAL_SECONDS = int(
    os.getenv("YTEL_SYNC_INTERVAL_SECONDS", "300")
)

YTEL_SYNC_TIMEZONE = os.getenv(
    "YTEL_SYNC_TIMEZONE", "America/Phoenix"
)

YTEL_SYNC_HOUR = int(
    os.getenv("YTEL_SYNC_HOUR", "3")
)

YTEL_SYNC_MINUTE = int(
    os.getenv("YTEL_SYNC_MINUTE", "0")
)

