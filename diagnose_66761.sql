SELECT r.ingestion_id, r.record_id, r.filename, r.local_path, r.source,
       r.status AS ingestion_status, r.transcription_status,
       LENGTH(COALESCE(r.transcription_text,'')) AS transcript_length,
       r.last_error, r.call_group_id, r.metadata_json
FROM ingestedrecordings r
WHERE r.record_id='66761'
   OR r.filename ILIKE '%66761%'
ORDER BY r.ingestion_id;

SELECT e.evaluation_id, e.call_uuid, e.call_group_id, e.qa_score,
       e.overall_status, e.grading_status, e.calibration_program,
       e.selected_calibration, e.review_reason, e.processing_error,
       e.transcript_status, e.transcript_length,
       e.grading_json::jsonb->>'call_type' AS call_type,
       e.grading_json::jsonb->>'non_gradable_reason' AS non_gradable_reason,
       e.grading_json::jsonb->>'qa_outcome' AS qa_outcome
FROM callevaluations e
WHERE e.call_group_id IN (
  SELECT call_group_id FROM ingestedrecordings
  WHERE record_id='66761' OR filename ILIKE '%66761%'
)
ORDER BY e.evaluation_id;
