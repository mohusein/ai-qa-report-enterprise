import json

from db import get_connection

conn = get_connection()
row = conn.execute(
    """SELECT e.grading_json,e.transcription_text,r.transcription_segments_json,
              r.metadata_json,e.call_group_id
       FROM CallEvaluations e
       LEFT JOIN CallGroupRecordings m ON m.call_group_id=e.call_group_id
       LEFT JOIN IngestedRecordings r ON r.ingestion_id=m.ingestion_id
       WHERE e.evaluation_id=187 ORDER BY r.ingestion_id LIMIT 1"""
).fetchone()
grading = json.loads(row[0] or "{}")
segments = json.loads(row[2] or "[]")
metadata = json.loads(row[3] or "{}")
tail = segments[-12:]
print({
    "call_group_id": row[4],
    "saved_call_type": grading.get("call_type"),
    "saved_summary": grading.get("summary"),
    "metadata_transfer_fields": {
        key: metadata.get(key) for key in (
            "is_transfer", "transfer_received", "transfer_ext", "transfer_evidence",
            "two_agent_conversation", "source_call_id", "linkedid", "conversation_id",
        ) if metadata.get(key) not in (None, "")
    },
    "tail_segment_count": len(tail),
    "tail_speakers": [x.get("speaker") for x in tail],
    "tail_timestamps": [(x.get("start"), x.get("end")) for x in tail],
    "tail_transfer_phrases": [
        phrase for phrase in (
            "transfer", "connect you", "bring", "specialist", "advisor", "hold",
            "hello", "how are you", "thank you",
        ) if phrase in " ".join(str(x.get("text") or "").casefold() for x in tail)
    ],
    "distinct_tail_speakers": len(set(str(x.get("speaker")) for x in tail if x.get("speaker") is not None)),
})
conn.close()
