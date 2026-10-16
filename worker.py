"""Compatibility entry point for the ingestion worker.

Batch processing lives in ingestion.worker. Keep worker imports pointed at that
implementation so claim handling, transcription, and grading share the same fixes.
For continuous processing, run ingestion_worker.py --continuous.
"""
from __future__ import annotations

import json

from ingestion.worker import (
    EmptyTranscriptionError,
    GradingOwnershipExpired,
    GroupHeartbeat,
    RecordingHeartbeat,
    evaluate_routed_call,
    process_downloaded_batch,
    recording_failure_result,
    resolve_agent_identity,
    save_owned_evaluation,
    transcribe_validated_audio,
    two_agent_not_applicable_result,
)

__all__ = [
    "EmptyTranscriptionError",
    "GradingOwnershipExpired",
    "GroupHeartbeat",
    "RecordingHeartbeat",
    "evaluate_routed_call",
    "process_downloaded_batch",
    "recording_failure_result",
    "resolve_agent_identity",
    "save_owned_evaluation",
    "transcribe_validated_audio",
    "two_agent_not_applicable_result",
]


if __name__ == "__main__":
    print(json.dumps(process_downloaded_batch()), flush=True)
