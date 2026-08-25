SELECT
  source,
  COALESCE(metadata_json::jsonb ->> 'source_color', '') AS source_color,
  COALESCE(metadata_json::jsonb ->> 'vicidial_system', '') AS vicidial_system,
  COALESCE(metadata_json::jsonb ->> 'campaign_id', '') AS campaign_id,
  COALESCE(metadata_json::jsonb ->> 'list_id', '') AS list_id,
  COALESCE(metadata_json::jsonb ->> 'database_program', '') AS database_program,
  COUNT(*) AS recordings
FROM ingestedrecordings
WHERE source LIKE 'vicidial_%'
GROUP BY 1, 2, 3, 4, 5, 6
ORDER BY 1, 4, 5;
