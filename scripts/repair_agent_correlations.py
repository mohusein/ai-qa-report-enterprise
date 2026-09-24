import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingestion.agent_correlation import repair_agent_correlations


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--since", default="2026-08-27")
    args = parser.parse_args()
    print(json.dumps(repair_agent_correlations(limit=max(1, args.limit), since=args.since)))
