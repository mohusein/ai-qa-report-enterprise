#!/bin/bash
# Run multiple API processes only when PostgreSQL is configured. Multiple
# SQLite-writing processes are intentionally avoided.
set -e
cd "$HOME/qa-report" || exit 1

api_workers="${API_WORKERS:-2}"
if [ -z "${DATABASE_URL:-}" ]; then
    api_workers=1
    echo "DATABASE_URL is blank; limiting the API to one SQLite-safe process." >&2
fi

exec "$HOME/qa-report/venv/bin/python" -m uvicorn api.main:app \
    --host "${API_HOST:-127.0.0.1}" \
    --port "${API_PORT:-8000}" \
    --workers "$api_workers"
