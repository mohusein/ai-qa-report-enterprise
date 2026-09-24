#!/bin/sh
# Start exactly one continuous worker for user-level deployments.
cd "$HOME/qa-report" || exit 1
exec flock -n "$HOME/qa-report/ingestion_worker.lock" \
    "$HOME/qa-report/venv/bin/python" \
    "$HOME/qa-report/ingestion_worker.py" --continuous
