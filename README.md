# AI QA Report

For the temporary Dockerized Windows `faster-whisper` worker and `.68` deployment,
see [WHISPER_WORKER_SETUP.md](WHISPER_WORKER_SETUP.md).

An auditable call-center QA application with a React command center, FastAPI,
configurable OpenAI GPT-4o/Deepgram transcription,
classifies rubric evidence with a local Ollama model, calculates scores in
Python, and supports supervisor approval or override.

## What makes scoring auditable

- A versioned 100-point rubric lives in `rubric.py`.
- The model classifies each criterion as pass, partial, fail, or not applicable.
- Passes require an exact, verifiable transcript quote.
- Python calculates the score; the model never chooses the final number.
- Critical failures cap a score at 59 and require supervisor review.
- Every evaluation records its rubric, prompt, and model version.
- Supervisor overrides are preserved in an immutable audit table.

## Requirements

- Python 3.10+
- [Ollama](https://ollama.com/) with `llama3.2`
- An OpenAI API key for the default GPT-4o transcription provider
- Node.js 20+ for the React interface

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
ollama pull llama3.2
```

Set `DEEPGRAM_API_KEY` in your local `.env` or production secret manager. An
ignored `deepgram_key.txt` file remains available only as a local-development
fallback; do not copy key files into deployment archives or source control.

Generate a dashboard password hash:

```bash
python security.py
```

### Transcription provider

The worker uses OpenAI GPT-4o transcription by default. Configure it in `.env`:

```text
TRANSCRIPTION_PROVIDER=openai
TRANSCRIPTION_MODEL=gpt-4o-transcribe
OPENAI_API_KEY=replace-with-your-project-key
ENABLE_TRANSCRIPTION_FALLBACK=false
TRANSCRIPTION_FALLBACK_PROVIDER=deepgram
```

Deepgram remains available as an explicit fallback. Provider failures are
recording-processing failures and never become agent QA failures. For
speaker-labeled transcription, change `TRANSCRIPTION_MODEL` to
`gpt-4o-transcribe-diarize`; the provider requests diarized JSON and automatic
voice-activity chunking.

### React command center

After generating the password hash, set these values:

```text
QA_DASHBOARD_USER=admin
QA_DASHBOARD_PASSWORD_HASH=pbkdf2_sha256$...
QA_SESSION_SECRET=replace-with-a-different-long-random-secret
FRONTEND_ORIGIN=http://localhost:5173
```

Start FastAPI:

```bash
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

In another terminal, start React:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. React uses an HTTP-only signed session cookie;
neither `OPENAI_API_KEY` nor `QA_API_KEY` is placed in browser code. The legacy
Streamlit dashboard remains temporarily available for rollback during the
migration.

The Phase-One React command center is transfer-oriented: it reads recordings
discovered by the configured dialer connectors, applies dependent dialer,
campaign, client, team, agent, result, date, and search filters, and displays
analytics plus detailed review evidence. Set `ENABLE_PHASE_ONE_IDR=false` to
keep the legacy IDR engine available but excluded from automatic Phase-One
grading. When no live rows match a view, charts are labeled `DEMO DATA`.

The backend provides `/api/v1/dashboard` and
`/api/v1/dashboard/filter-options`; the paginated `/api/v1/calls` endpoint
accepts the same metadata filters. Client resolution prefers database/script
metadata and labels uncertain records `Unmapped Client` for review. Use
`SRC=DEBT` and `TYPE=29` for Consumer Relief Group Debt, `SRC=Magnolia` and
`TYPE=37` for Magnolia, and the supplied VA/ICONIC metadata for VA.

Set the resulting value before launching the dashboard:

```bash
export QA_DASHBOARD_USER="admin"
export QA_DASHBOARD_PASSWORD_HASH='pbkdf2_sha256$...'
streamlit run dashboard.py
```

PowerShell:

```powershell
$env:QA_DASHBOARD_USER = "admin"
$env:QA_DASHBOARD_PASSWORD_HASH = 'pbkdf2_sha256$...'
streamlit run dashboard.py
```

Optional model configuration:

```bash
export QA_MODEL="llama3.2"
export LOCAL_AI_BASE_URL="http://localhost:11434/v1"
```

## Workflows

Process one recording:

```bash
python app.py recording.wav --uuid call-123 --agent-id 505 --duration 320
```

Batch-grade transcripts by placing `.txt` files in `output/` and running:

```bash
python criteria.py
```

The supported transcript filename format is
`Agent_Name-PhoneNumber-YYYY-MM-DD.txt`.

## Automatic SFTP recording ingestion

The ingestion service supports archive folders such as:

```text
/home/archive/2026-07-14/
20260714-074726_3696729_7634538581_VA_V7140747160003696729_gborrego-all.mp3
```

It extracts the timestamp, record ID, phone, loan hint, source call ID, agent
username, and recording scope. Phone numbers are never written to ordinary sync
logs. Each file must be observed unchanged twice and must meet the configured
minimum age before it can be downloaded.

Configure the `SFTP_*` variables from `.env.example`. Production requirements:

- Use a read-only SFTP service account restricted to `/home/archive`.
- Use an SSH private key rather than a password.
- Provision `SFTP_KNOWN_HOSTS_FILE` through a trusted administrator and verify
  the server fingerprint out of band. The connector rejects unknown host keys.
- Keep the key and known-hosts files readable only by the application account.

Run one discovery/download cycle manually:

```bash
python sftp_sync.py
```

The first cycle records a file observation. A later unchanged observation can
download it into `ingested_audio/` and mark it `downloaded`. Process the next
downloaded batch with:

```bash
python ingestion_worker.py
```

Set `ENABLE_SFTP_INGESTION=true` before running `deploy.sh` to install systemd
timers for both commands. The sync checks the current and previous source-date
folders by default. Inspect them with:

```bash
systemctl list-timers 'qa-*'
journalctl -u qa-sftp-sync.service -n 100 --no-pager
journalctl -u qa-ingestion-worker.service -n 100 --no-pager
```

`ingestion/metadata_client.py` contains the extension point for the custom
system API. It currently returns no additional data until a sanitized API
response and authentication method are available.

## Database

The application uses SQLite at `qa_reports.db`; no database server or schema
command is required. `init_db()` creates the schema and applies additive
migrations automatically. The database and WAL files are ignored by Git.

SQLite is appropriate for a single-instance deployment. Before running multiple
web or worker instances, migrate the persistence layer to PostgreSQL.

### PostgreSQL production mode

SQLite remains the default for the controlled 10-recording test. To use
PostgreSQL, create an empty database and set:

```text
DATABASE_URL=postgresql://qa_user:password@database-host:5432/qa_report
```

Then run:

```bash
python -c "from db import init_db; init_db()"
```

Use a secret manager for the real URL. Setting `DATABASE_URL` changes the active
database; it does not copy existing SQLite records. Perform a reviewed data
migration before retiring a populated SQLite database.

PostgreSQL workers claim jobs with `FOR UPDATE SKIP LOCKED`, allowing several
workers to process the queue without selecting the same recording. SQLite is
limited to controlled single-server testing.

## Portal API

Generate a long random `QA_API_KEY`, store it in `.env`, and start the API:

```bash
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Available endpoints include:

```text
GET  /health
GET  /api/v1/metrics
GET  /api/v1/ingestions
GET  /api/v1/calls
GET  /api/v1/evaluations/{evaluation_id}
POST /api/v1/evaluations/{evaluation_id}/review
```

All `/api/v1` requests require an `X-API-Key` header. Keep the API bound to
localhost until it is placed behind the company's authenticated HTTPS portal or
reverse proxy. API-key authentication is an integration foundation, not a
replacement for the company's SSO and role-based authorization.

## Queue recovery and retention

Workers atomically claim batches and recover jobs left in `processing` longer
than `INGESTION_WORKER_STALE_MINUTES`. Temporary failures retry up to the
configured attempt limit.

Preview local audio cleanup without deleting anything:

```bash
python maintenance.py
```

After management approves the retention values, apply them manually:

```bash
python maintenance.py --apply
```

`ENABLE_RETENTION_CLEANUP=true` lets `deploy.sh` install a daily systemd timer.
The cleaner refuses to delete paths outside `INGEST_DIR`. Original SFTP files
are never changed or deleted.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

GitHub Actions runs the suite for pushes and pull requests.

## Security and privacy

- Authentication is fail-closed: the dashboard will not load without a password hash.
- XSRF and CORS protections are enabled.
- Uploaded audio is limited to 100 MB and deleted after processing.

## High-volume operation

For thousands of recordings per day:

- Use PostgreSQL through `DATABASE_URL`; SQLite should use only one worker.
- Run `python ingestion_worker.py --continuous` under a process supervisor.
- With PostgreSQL, run multiple workers. Queue claims use
  `FOR UPDATE SKIP LOCKED`, so each recording is claimed once.
- Dashboard uploads enter the durable queue and return immediately instead of
  holding the browser open during transcription and grading.
- Dashboard audit reads are paginated and aggregate metrics are calculated in
  SQL, keeping transcript and grading payloads bounded to the selected page.
- Size workers to transcription and model-service capacity. Extra workers
  cannot compensate for an undersized model server or API quota.
- Give each recording server a unique `SFTP_SOURCE_NAME`.

## Multi-recording conversations

Every downloaded file remains an individual `IngestedRecordings` row with its
own transcript. The worker assigns each row to a `CallGroups` conversation and
stores membership in `CallGroupRecordings`. A verified source `linkedid`,
`interaction_id`, or session ID takes priority. Without one, grouping requires
the same normalized caller, agent, source-local date, and no more than the
configured gap between recording legs. Missing fallback values cause a
recording to be isolated rather than guessed into another call.

```text
CALL_GROUP_GAP_MINUTES=5
CALL_GROUP_QUIET_MINUTES=5
```

The worker waits for the expected segment count, when supplied, or for the
quiet period. It then orders segment transcripts by source start time, inserts
visible segment boundaries, and creates one evaluation keyed by
`call_group_id`. A late segment reopens the same group and updates that one
evaluation after the next readiness period.

VICIdial source table and column names are configured with the
`VICIDIAL_RECORDING_TABLE` and `VICIDIAL_COL_*` environment variables. Optional
identifier mappings should remain blank until the source schema confirms them;
in particular, do not map a call-leg `uniqueid` as `linkedid`.

## Non-IDR script calibration shadow mode

Debt, VA, and Magnolia/VA script classification is isolated behind an explicit
post-IDR boundary. The existing evaluator runs first. Calls confirmed as IDR by
that unchanged result never invoke the non-IDR classifier and never receive a
row in `NonIDRScriptEvaluations`.

The feature is off by default. To collect non-IDR comparisons without changing
official grades:

```text
ENABLE_NON_IDR_SCRIPT_CLASSIFICATION=true
NON_IDR_SCRIPT_CLASSIFICATION_MODE=shadow
```

Shadow mode classifies the complete grouped transcript as DEBT, VA, MAGVA, or
UNKNOWN_SCRIPT, grades only the selected approved script, and stores a separate
comparison result. Confidence below 0.85 requires review; below 0.65 becomes
UNKNOWN_SCRIPT. The dashboard's Non-IDR Shadow tab supports an authenticated
manual classification override with reviewer identity and a required reason.

## VICIdial database recording ingestion

The optional VICIdial connector reads recent recording URLs from the standard
`asterisk.recording_log` table and downloads them into the existing durable
queue. Configure the `VICIDIAL_*` variables in `.env`, using a dedicated MySQL
account with `SELECT` permission only on `asterisk.recording_log`.

Run one synchronization cycle with:

```bash
python vicidial_db_sync.py
```

Downloads are restricted to `VICIDIAL_RECORDING_BASE_URL`, checksummed, and
de-duplicated through `IngestedRecordings`. The connector never updates the
VICIdial database or deletes archive files.

- Phone numbers are masked in CSV exports.
- User-controlled dashboard values are HTML-escaped.
- `deploy.sh` binds Streamlit to localhost; use an SSH tunnel or TLS reverse proxy.

Call recordings and transcripts can contain sensitive personal information.
Before production use, confirm recording consent, data-retention, access-control,
and deletion requirements with qualified legal and security reviewers.

## Production roadmap

The next architectural milestone is moving transcription and grading out of the
Streamlit process into a background job worker with retryable job states, object
storage, and PostgreSQL. That is required for multi-instance scaling and robust
large-batch processing.
