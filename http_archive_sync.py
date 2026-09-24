"""Discover and queue recordings from the HTTP archive."""
import argparse
import json
from datetime import date

from ingestion.http_archive_connector import HTTPArchiveConnector


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--date", action="append",
        help="Archive date in YYYY-MM-DD format; repeat for multiple dates.",
    )
    args = parser.parse_args()
    dates = [date.fromisoformat(value) for value in args.date] if args.date else None
    print(json.dumps(HTTPArchiveConnector().sync(dates), indent=2))
