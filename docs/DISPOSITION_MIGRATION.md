# Disposition normalization migration

`db.init_db()` performs an idempotent additive migration. It adds normalized
disposition fields to `IngestedRecordings`, creates lookup indexes, and backfills
only rows whose `canonical_disposition` is null. The original metadata and raw
disposition are never overwritten.

The graded-recording search migration also adds nullable `lead_id`, backfills it
from existing recording metadata, and creates `idx_ingestion_source_lead` on
`(source, lead_id)`. Phone numbers remain authoritative in each dialer's
`vicidial_list.phone_number`; the migration does not copy or overwrite raw phone
numbers.
PostgreSQL also receives the idempotent `trg_fill_ingestion_lead_id` trigger so
older running workers that already place `lead_id` in `metadata_json` populate
the indexed column without requiring an ingestion restart.

Before production deployment, back up PostgreSQL and run the application image
against a restored or disposable copy. Confirm the emitted
`disposition_backfill` counts and inspect aggregate results only:

```sql
SELECT source, raw_disposition, canonical_disposition,
       disposition_resolution_status, COUNT(*)
FROM IngestedRecordings
GROUP BY source, raw_disposition, canonical_disposition,
         disposition_resolution_status;
```

Rollback is application-first: stop the new workers, deploy the previous image,
and leave the additive nullable columns in place. They are ignored by older code.
If schema removal is required later, first back up the database, drop
`idx_ingestion_disposition` and `idx_ingestion_disposition_call`, then drop only
the six disposition columns in a separately approved maintenance window. No
rollback step deletes recordings, evaluations, transcripts, or original metadata.
The search-only rollback may additionally drop `idx_ingestion_source_lead` and
the nullable `lead_id` column after reverting the application image. Drop
`trg_fill_ingestion_lead_id` and `qa_fill_ingestion_lead_id()` before dropping
the column.

The agent disposition page is not part of this repository. It belongs to the
VICIdial web installation and must be changed in that installation's agent UI
(commonly `agc/vicidial.php` plus campaign disposition configuration in
`vicidial_campaign_statuses`/`vicidial_statuses`). The exact customized PHP file
and campaign configuration must be confirmed on each VICIdial host before editing;
this repository does not ship those files.
