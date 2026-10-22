"""Recover only the recordings of an explicitly requested failed-call job."""
import json
import math
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from audio_validation import probe_audio_format
from config import INGEST_DIR, INGESTION_WORKER_STALE_MINUTES
from db import utc_now
from engine import QAEngine
from ingestion.call_grouping import store_segment_transcript
from ingestion.worker import transcribe_validated_audio, EmptyTranscriptionError, RecordingHeartbeat
from ingestion.ringback import has_ringback
from transcript_segments import canonicalize_segments

RECOVERY_GRADING_VERSION = "failed-call-recovery-v1"
RINGING_CONFIRMED_VERSION = "failed-call-ringing-confirmed-v1"


def recover_call_recordings(conn, group_id, *, ringing_confirmed=False):
    rows = conn.execute("SELECT * FROM IngestedRecordings WHERE call_group_id=? ORDER BY ingestion_id", (group_id,)).fetchall()
    if not rows:
        raise RuntimeError("No recordings are available for this call.")
    root = Path(INGEST_DIR).resolve()
    for row in rows:
        metadata = json.loads(row["metadata_json"] or "{}")
        if not isinstance(metadata, dict):
            raise RuntimeError("Recording metadata is invalid.")
        if str(metadata.get("source_program", "")).upper() == "IDR":
            raise RuntimeError("IDR recovery is not enabled.")
        try:
            stored_segments = json.loads(row["transcription_segments_json"] or "[]")
        except (ValueError, TypeError):
            stored_segments = []
        segments = canonicalize_segments(stored_segments if isinstance(stored_segments, list) else [])
        needs_transcript = not str(row["transcription_text"] or "").strip() or not segments
        if ringing_confirmed and (len(rows) != 1 or str(row["transcription_text"] or "").strip()):
            raise RuntimeError("Ringing-only confirmation is limited to one recording with no transcript. The saved grade was not changed.")
        duration = metadata.get("audio_duration_seconds")
        needs_duration = isinstance(duration, bool) or not isinstance(duration, (float, int)) or not math.isfinite(duration) or duration <= 0
        if not needs_transcript and not needs_duration:
            continue
        path = Path(row["local_path"] or "").resolve()
        if root not in path.parents:
            path = (root / Path(row["local_path"] or "").name).resolve()
        if root not in path.parents or not path.is_file():
            raise RuntimeError("The stored audio is unavailable. Recover the recording before regrading.")
        token = uuid4().hex
        claim = conn.execute("""UPDATE IngestedRecordings SET processing_token=?,status='transcribing',updated_at=?
          WHERE ingestion_id=? AND processing_token IS NULL AND status NOT IN ('transcribing','processing','grading')""",
          (token, utc_now(), row["ingestion_id"]))
        conn.commit()
        if claim.rowcount != 1:
            raise RuntimeError("This recording is already being processed. Try again when it finishes.")
        heartbeat = RecordingHeartbeat(
            [{"ingestion_id": row["ingestion_id"], "processing_token": token}],
            min(30.0, float(INGESTION_WORKER_STALE_MINUTES) * 20),
        )
        try:
            heartbeat.start()
            if needs_transcript:
                # Reuse an already failed empty-ASR attempt rather than send
                # the same recording to a model again just to confirm ringing.
                previous = conn.execute("SELECT processing_error,regrade_error FROM CallEvaluations WHERE call_group_id=?", (group_id,)).fetchall()
                empty_before = any(
                    str(item[field] or "").startswith("EmptyTranscriptionError:")
                    for item in previous for field in ("processing_error", "regrade_error")
                )
                ringback = len(rows) == 1 and not str(row["transcription_text"] or "").strip() and has_ringback(path)
                if ringing_confirmed and ringback and empty_before:
                    return {"ringing_only": True}
                if ringing_confirmed:
                    raise RuntimeError("Ringing-only confirmation requires an empty transcription and matching ringback audio. The saved grade was not changed.")
                if ringback and empty_before:
                    raise EmptyTranscriptionError("Ringing detected with no usable transcription. Listen to the recording; if there is no conversation, use Mark ringing only. No grade was changed.")
                engine = QAEngine()
                # Chunking needs writable scratch space. Never write beside the
                # source recording, which is mounted read-only in the API.
                with tempfile.TemporaryDirectory(prefix="qa-failed-call-") as scratch:
                    working = Path(scratch) / ("recording" + path.suffix)
                    shutil.copyfile(path, working)
                    try:
                        transcript, audio_metadata = transcribe_validated_audio(engine, working, metadata)
                    except EmptyTranscriptionError:
                        if ringback:
                            raise EmptyTranscriptionError("Ringing detected with no usable transcription. Listen to the recording; if there is no conversation, use Mark ringing only. No grade was changed.") from None
                        raise
                    result = getattr(engine, "last_transcription_result", None)
                    if result is None or not canonicalize_segments(result.segments_as_dicts()):
                        raise RuntimeError("Transcription returned no usable timestamps. The call was not graded.")
                    if not store_segment_transcript(conn, row["ingestion_id"], transcript, result, processing_token=token):
                        raise RuntimeError("Recording ownership changed; transcription was not saved.")
                    metadata.update(audio_metadata)
            else:
                metadata["audio_duration_seconds"] = probe_audio_format(path).duration_seconds
            saved = conn.execute("""UPDATE IngestedRecordings SET metadata_json=?,status='completed',processing_token=NULL,last_error=NULL,updated_at=?
              WHERE ingestion_id=? AND processing_token=?""", (json.dumps(metadata), utc_now(), row["ingestion_id"], token))
            if saved.rowcount != 1:
                raise RuntimeError("Recording ownership changed; recovery was not saved.")
            conn.commit()
        finally:
            # A ringback result returns without storing a fabricated transcript.
            # Always release our claim, including early returns and failures.
            heartbeat.stop()
            conn.rollback()
            conn.execute("UPDATE IngestedRecordings SET status=?,processing_token=NULL,updated_at=? WHERE ingestion_id=? AND processing_token=?",
                         (row["status"], utc_now(), row["ingestion_id"], token))
            conn.commit()
