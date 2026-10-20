"""
Central configuration for the QA Report system.
"""
import json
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
    "Conventional, Consumer Relief Group, debt relief, Freedom, Accredited, "
    "National Debt Relief, Pacific Debt, New Era, Turnbull, Achieve, GRT, "
    "equity disbursement, federal tax debt, unsecured personal loans",
).strip()
# xAI adapter configuration; credentials remain environment-only.
XAI_API_KEY = os.getenv("XAI_API_KEY", "")
XAI_STT_BASE_URL = os.getenv("XAI_STT_BASE_URL", "https://api.x.ai/v1").rstrip("/")
XAI_STT_LANGUAGE = os.getenv("XAI_STT_LANGUAGE", "en")
XAI_STT_FORMAT = os.getenv("XAI_STT_FORMAT", "true").lower() in {"1", "true", "yes"}
XAI_STT_MULTICHANNEL = os.getenv("XAI_STT_MULTICHANNEL", "false").lower() in {"1", "true", "yes"}
XAI_STT_TIMEOUT_SECONDS = max(1, float(os.getenv("XAI_STT_TIMEOUT_SECONDS", "120")))
XAI_STT_MAX_RETRIES = max(0, int(os.getenv("XAI_STT_MAX_RETRIES", "2")))
LOCAL_WHISPER_MODEL = os.getenv("LOCAL_WHISPER_MODEL", "small.en").strip()
# Optional batch provider; selecting it still requires an explicit API key.
XAI_API_KEY = os.getenv("XAI_API_KEY", "").strip()
XAI_STT_BASE_URL = os.getenv("XAI_STT_BASE_URL", "https://api.x.ai/v1").rstrip("/")
XAI_STT_LANGUAGE = os.getenv("XAI_STT_LANGUAGE", "en").strip()
XAI_STT_FORMAT = os.getenv("XAI_STT_FORMAT", "true").strip().lower() in {"1", "true", "yes", "on"}
XAI_STT_MULTICHANNEL = os.getenv("XAI_STT_MULTICHANNEL", "false").strip().lower() in {"1", "true", "yes", "on"}
XAI_STT_TIMEOUT_SECONDS = max(1.0, float(os.getenv("XAI_STT_TIMEOUT_SECONDS", "1800")))
XAI_STT_MAX_RETRIES = max(0, min(5, int(os.getenv("XAI_STT_MAX_RETRIES", "2"))))
LOCAL_WHISPER_DEVICE = os.getenv("LOCAL_WHISPER_DEVICE", "cpu").strip().lower()
LOCAL_WHISPER_COMPUTE_TYPE = os.getenv("LOCAL_WHISPER_COMPUTE_TYPE", "int8").strip()
LOCAL_WHISPER_CPU_THREADS = max(0, int(os.getenv("LOCAL_WHISPER_CPU_THREADS", "4")))
LOCAL_WHISPER_MODEL_DIR = os.getenv("LOCAL_WHISPER_MODEL_DIR", "/models/faster-whisper")
WHISPER_API_URL = os.getenv("WHISPER_API_URL", "").rstrip("/")
WHISPER_API_KEY = os.getenv("WHISPER_API_KEY", "")
WHISPER_TIMEOUT = max(5.0, float(os.getenv("WHISPER_TIMEOUT", "1800")))
WHISPER_RETRY_SECONDS = max(5, int(os.getenv("WHISPER_RETRY_SECONDS", "60")))
WHISPER_BEAM_SIZE = max(1, int(os.getenv("WHISPER_BEAM_SIZE", "5")))
WHISPER_VAD_MIN_SILENCE_MS = max(0, int(os.getenv("WHISPER_VAD_MIN_SILENCE_MS", "500")))
WHISPER_NAME_HINTS_ENABLED = os.getenv("WHISPER_NAME_HINTS_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
WHISPER_MAX_HINT_CHARS = max(100, int(os.getenv("WHISPER_MAX_HINT_CHARS", "800")))
ENABLE_NAME_SECOND_PASS = os.getenv("ENABLE_NAME_SECOND_PASS", "false").strip().lower() in {"1", "true", "yes", "on"}
NAME_SECOND_PASS_MODEL = os.getenv("NAME_SECOND_PASS_MODEL", "medium.en").strip()
NAME_SECOND_PASS_SECONDS = max(15, int(os.getenv("NAME_SECOND_PASS_SECONDS", "60")))
NAME_SECOND_PASS_CONFIDENCE_THRESHOLD = float(os.getenv("NAME_SECOND_PASS_CONFIDENCE_THRESHOLD", "0.65"))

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
MINIMUM_GRADABLE_SCRIPT_STEPS = {
    "DEBT": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_DEBT", "3"))),
    "VA": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_VA", "3"))),
    "MAGNOLIA": max(1, int(os.getenv("MINIMUM_GRADABLE_SCRIPT_STEPS_MAGNOLIA", "3"))),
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
SFTP_LOOKBACK_DAYS = int(os.getenv("SFTP_LOOKBACK_DAYS", "30"))
SFTP_MIN_FILE_AGE_SECONDS = int(os.getenv("SFTP_MIN_FILE_AGE_SECONDS", "120"))
SFTP_MAX_DOWNLOADS_PER_RUN = int(os.getenv("SFTP_MAX_DOWNLOADS_PER_RUN", "100"))
SFTP_MAX_ATTEMPTS = int(os.getenv("SFTP_MAX_ATTEMPTS", "3"))

# --- Post-grading recording backup ---
GRADED_BACKUP_ENABLED = os.getenv("GRADED_BACKUP_ENABLED", "false").lower() in {
    "1", "true", "yes", "on",
}
GRADED_BACKUP_HOST = os.getenv("GRADED_BACKUP_HOST", "")
GRADED_BACKUP_PORT = int(os.getenv("GRADED_BACKUP_PORT", "22"))
GRADED_BACKUP_USERNAME = os.getenv("GRADED_BACKUP_USERNAME", "")
GRADED_BACKUP_PASSWORD = os.getenv("GRADED_BACKUP_PASSWORD", "")
GRADED_BACKUP_ROOT = os.getenv("GRADED_BACKUP_ROOT", "/home/mulki/graded-recordings")
GRADED_BACKUP_KNOWN_HOSTS_FILE = os.getenv("GRADED_BACKUP_KNOWN_HOSTS_FILE", "")
GRADED_BACKUP_MAX_ATTEMPTS = max(1, int(os.getenv("GRADED_BACKUP_MAX_ATTEMPTS", "10")))


# --- RGBY source recording server information ---
GREEN_SFTP_SERVER = os.getenv("GREEN_SFTP_SERVER", "")
GREEN_SFTP_PORT = int(os.getenv("GREEN_SFTP_PORT", "22"))
GREEN_SFTP_NAME = os.getenv("GREEN_SFTP_NAME", "")
GREEN_SFTP_USER = os.getenv("GREEN_SFTP_USER", "")
GREEN_SFTP_PASSWORD = os.getenv("GREEN_SFTP_PASSWORD", "")

BLUE_SFTP_SERVER = os.getenv("BLUE_SFTP_SERVER", "")
BLUE_SFTP_PORT = int(os.getenv("BLUE_SFTP_PORT", "22"))
BLUE_SFTP_NAME = os.getenv("BLUE_SFTP_NAME", "")
BLUE_SFTP_USER = os.getenv("BLUE_SFTP_USER", "")
BLUE_SFTP_PASSWORD = os.getenv("BLUE_SFTP_PASSWORD", "")

RED_SFTP_SERVER = os.getenv("RED_SFTP_SERVER", "")
RED_SFTP_PORT = int(os.getenv("RED_SFTP_PORT", "22"))
RED_SFTP_NAME = os.getenv("RED_SFTP_NAME", "")
RED_SFTP_USER = os.getenv("RED_SFTP_USER", "")
RED_SFTP_PASSWORD = os.getenv("RED_SFTP_PASSWORD", "")

# --- VICIdial dialer recording server mapping ---
DIALER_SERVERS = {
    "Red Vici": {
        "host": RED_SFTP_SERVER,
        "port": RED_SFTP_PORT,
        "name": RED_SFTP_NAME,
        "username": RED_SFTP_USER,
        "password": RED_SFTP_PASSWORD,
        "root": os.getenv("RED_SFTP_ROOT", "/home/recordings/VA"),
        "program": "VA",
    },

    "Blue Vici": {
        "host": BLUE_SFTP_SERVER,
        "port": BLUE_SFTP_PORT,
        "name": BLUE_SFTP_NAME,
        "username": BLUE_SFTP_USER,
        "password": BLUE_SFTP_PASSWORD,
        "root": os.getenv("BLUE_SFTP_ROOT", "/home/archive/DEBT"),
        "program": "DEBT",
    },

    "Green Vici": {
        "host": GREEN_SFTP_SERVER,
        "port": GREEN_SFTP_PORT,
        "name": GREEN_SFTP_NAME,
        "username": GREEN_SFTP_USER,
        "password": GREEN_SFTP_PASSWORD,
        "root": os.getenv("GREEN_SFTP_ROOT", "/home/recordings/DEBT_MAG"),
        "program": "VA",
    },
}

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
GREEN_DB_HOST = os.getenv("GREEN_DB_HOST", "")
GREEN_DB_PORT = int(os.getenv("GREEN_DB_PORT", "3306"))
GREEN_DB_NAME = os.getenv("GREEN_DB_NAME", "")
GREEN_DB_USER = os.getenv("GREEN_DB_USER", "")
GREEN_DB_PASSWORD = os.getenv("GREEN_DB_PASSWORD", "")

BLUE_DB_HOST = os.getenv("BLUE_DB_HOST", "")
BLUE_DB_PORT = int(os.getenv("BLUE_DB_PORT", "3306"))
BLUE_DB_NAME = os.getenv("BLUE_DB_NAME", "")
BLUE_DB_USER = os.getenv("BLUE_DB_USER", "")
BLUE_DB_PASSWORD = os.getenv("BLUE_DB_PASSWORD", "")

RED_DB_HOST = os.getenv("RED_DB_HOST", "")
RED_DB_PORT = int(os.getenv("RED_DB_PORT", "3306"))
RED_DB_NAME = os.getenv("RED_DB_NAME", "")
RED_DB_USER = os.getenv("RED_DB_USER", "")
RED_DB_PASSWORD = os.getenv("RED_DB_PASSWORD", "")

#-- for grade attempts counter
GRADING_MAX_ATTEMPTS = 3

# --- VICIdial database recording ingestion ---
ENABLE_VICIDIAL_FTP_RECORDINGS = os.getenv(
    "ENABLE_VICIDIAL_FTP_RECORDINGS", "true"
).lower() in {"1", "true", "yes", "on"}
VICIDIAL_FTP_TIMEOUT = max(5, int(os.getenv("VICIDIAL_FTP_TIMEOUT", "60")))


def _ftp_route(color: str, default_host: str, default_root: str, rewrites: dict) -> dict:
    prefix = color.upper()
    sftp_host = os.getenv(f"{prefix}_SFTP_SERVER", "")
    return {
        "color": color.title(),
        "enabled": os.getenv(f"{prefix}_VICIDIAL_ENABLED", "true").lower()
        in {"1", "true", "yes", "on"},
        "db_host": os.getenv(f"{prefix}_DB_HOST", ""),
        "db_port": int(os.getenv(f"{prefix}_DB_PORT", "3306")),
        "db_name": os.getenv(f"{prefix}_DB_NAME", "asterisk"),
        "db_user": os.getenv(f"{prefix}_DB_USER", ""),
        "db_password": os.getenv(f"{prefix}_DB_PASSWORD", ""),
        "ftp_host": os.getenv(f"{prefix}_FTP_HOST", default_host),
        "ftp_port": int(os.getenv(f"{prefix}_FTP_PORT", "21")),
        "ftp_username": os.getenv(f"{prefix}_FTP_USERNAME", ""),
        "ftp_password": os.getenv(f"{prefix}_FTP_PASSWORD", ""),
        "ftp_root": os.getenv(
            f"{prefix}_FTP_BASE_PATH", os.getenv(f"{prefix}_FTP_ROOT", default_root)
        ),
        "ftp_path_template": os.getenv(
            f"{prefix}_FTP_PATH_TEMPLATE", f"{default_root}/{{date}}/{{filename}}"
        ),
        "ftp_date_format": os.getenv(f"{prefix}_FTP_DATE_FORMAT", "%Y-%m-%d"),
        "ftp_passive": os.getenv(f"{prefix}_FTP_PASSIVE", "true").lower()
        in {"1", "true", "yes", "on"},
        "ftp_tls": os.getenv(f"{prefix}_FTP_TLS", "false").lower()
        in {"1", "true", "yes", "on"},
        "recording_protocol": os.getenv(
            f"{prefix}_RECORDING_PROTOCOL", "sftp" if sftp_host else "ftp"
        ).strip().lower(),
        "sftp_host": sftp_host,
        "sftp_port": int(os.getenv(f"{prefix}_SFTP_PORT", "22")),
        "sftp_username": os.getenv(f"{prefix}_SFTP_USER", ""),
        "sftp_password": os.getenv(f"{prefix}_SFTP_PASSWORD", ""),
        "sftp_known_hosts_file": os.getenv(
            f"{prefix}_SFTP_KNOWN_HOSTS_FILE", SFTP_KNOWN_HOSTS_FILE
        ),
        "http_rewrites": rewrites,
    }


VICIDIAL_SOURCE_ROUTES = {
    "red": _ftp_route("red", "206.80.213.21", "/RecordingsVA", {
        "192.168.0.28": "206.80.213.28", "192.168.0.27": "206.80.213.27",
        "192.168.0.29": "206.80.213.29",
    }),
    "green": _ftp_route("green", "206.80.213.23", "/recordings", {
        "192.168.0.25": "67.132.250.181",
    }),
    "blue": _ftp_route("blue", "192.168.8.54", "/recordings", {
        "192.168.9.29": "65.132.159.78",
    }),
}
VICIDIAL_CLIENT_MAPPING_JSON = os.getenv("VICIDIAL_CLIENT_MAPPING_JSON", "{}")


def _json_mapping(name: str, defaults: dict) -> dict:
    try:
        configured = json.loads(os.getenv(name, "{}") or "{}")
    except json.JSONDecodeError:
        configured = {}
    return {**defaults, **configured} if isinstance(configured, dict) else dict(defaults)


# These are the stable source identifiers persisted by the three active
# VICIdial connectors. Environment JSON can add or override routes safely.
DIALER_CALIBRATION_MAP = {
    str(key).strip().casefold(): str(value).strip().upper()
    for key, value in _json_mapping("DIALER_CALIBRATION_MAP_JSON", {
        "vicidial_red": "VA",
        "vicidial_green": "MAGNOLIA",
        "vicidial_blue": "DEBT",
    }).items()
}
_ROUTE_DEFAULTS = {
    "vicidial_red|campaign:VA": "VA",
    "vicidial_green|campaign:MOR": "MAGNOLIA",
    "vicidial_green|campaign:10900": "MAGNOLIA",
    "vicidial_blue|campaign:DEBT": "DEBT",
    "vicidial_blue|list:2026070216": "DEBT",
    "vicidial_blue|list:2026073017": "DEBT",
    "vicidial_blue|list:202607306": "DEBT",
    "vicidial_blue|list:70120266": "DEBT",
}
_ROUTE_CONFIG = _json_mapping("CALIBRATION_ROUTES_JSON", _ROUTE_DEFAULTS)
CALIBRATION_ROUTES = {
    tuple(part.strip().casefold() for part in key.split("|", 1)): str(value).strip().upper()
    for key, value in _ROUTE_CONFIG.items()
    if isinstance(key, str) and "|" in key
}
VICIDIAL_DB_HOST = os.getenv("VICIDIAL_DB_HOST", "")
VICIDIAL_DB_PORT = int(os.getenv("VICIDIAL_DB_PORT", "3306"))
VICIDIAL_DB_NAME = os.getenv("VICIDIAL_DB_NAME", "asterisk")
VICIDIAL_DB_USER = os.getenv("VICIDIAL_DB_USER", "")
VICIDIAL_DB_PASSWORD = os.getenv("VICIDIAL_DB_PASSWORD", "")
ENABLE_VICIDIAL_DB_INGESTION = os.getenv(
    "ENABLE_VICIDIAL_DB_INGESTION", "true"
).lower() in {"1", "true", "yes", "on"}
VICIDIAL_SYNC_INTERVAL_SECONDS = max(
    30, int(os.getenv("VICIDIAL_SYNC_INTERVAL_SECONDS", "300"))
)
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
VICIDIAL_TRANSFER_ONLY = os.getenv("VICIDIAL_TRANSFER_ONLY", "true").lower() in {
    "1", "true", "yes", "on"
}
VICIDIAL_TRANSFER_STATUSES = tuple(
    value.strip().upper()
    for value in os.getenv("VICIDIAL_TRANSFER_STATUSES", "XFER").split(",")
    if value.strip()
)
VICIDIAL_ELIGIBLE_DISPOSITION = os.getenv(
    "VICIDIAL_ELIGIBLE_DISPOSITION", "XFER"
).strip().upper()
VICIDIAL_TRACKED_DISPOSITIONS = tuple(
    value.strip().upper()
    for value in os.getenv("VICIDIAL_TRACKED_DISPOSITIONS", "XFER,XFERNA,HH").split(",")
    if value.strip()
)
ALLOW_LAST_FOUR_PHONE_SEARCH = os.getenv(
    "ALLOW_LAST_FOUR_PHONE_SEARCH", "false"
).strip().lower() in {"1", "true", "yes", "on"}
VICIDIAL_ENABLED_CAMPAIGNS = tuple(
    value.strip().upper()
    for value in os.getenv("VICIDIAL_ENABLED_CAMPAIGNS", "").split(",")
    if value.strip()
)
VICIDIAL_EXCLUDED_CAMPAIGNS = tuple(
    value.strip().upper()
    for value in os.getenv("VICIDIAL_EXCLUDED_CAMPAIGNS", "").split(",")
    if value.strip()
)
VICIDIAL_URL_REWRITE_RULES = os.getenv("VICIDIAL_URL_REWRITE_RULES", "{}")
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
ENABLE_RETENTION_CLEANUP = os.getenv("ENABLE_RETENTION_CLEANUP", "false").lower() in {
    "1", "true", "yes", "on"
}
API_KEY = os.getenv("QA_API_KEY", "")
DASHBOARD_AUTH_ENABLED = os.getenv("DASHBOARD_AUTH_ENABLED", "true").strip().lower() in {
    "1", "true", "yes", "on",
}
INTERNAL_ANONYMOUS_REVIEW_ENABLED = os.getenv(
    "INTERNAL_ANONYMOUS_REVIEW_ENABLED", "false"
).strip().lower() in {"1", "true", "yes", "on"}
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").rstrip("/")
QA_SESSION_SECRET = os.getenv("QA_SESSION_SECRET", "")
QA_SESSION_TTL_SECONDS = max(300, int(os.getenv("QA_SESSION_TTL_SECONDS", "28800")))
AUDIO_TOKEN_TTL_SECONDS = max(
    60, min(900, int(os.getenv("AUDIO_TOKEN_TTL_SECONDS", "300")))
)
QA_REVIEWERS = tuple(
    value.strip() for value in os.getenv("QA_REVIEWERS", "").split(",") if value.strip()
)
MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "1024")))
ALLOW_MANUAL_UPLOAD = os.getenv("ALLOW_MANUAL_UPLOAD", "false").lower() in {
    "1", "true", "yes", "on"
}
