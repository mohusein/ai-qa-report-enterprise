# Read-only QA Assistant

The floating dashboard assistant calls `POST /api/v1/assistant/chat`. The server
selects an allow-listed read-only data function; it never executes model-generated
SQL. It inherits dashboard authentication. Transcript excerpts are available only
to authenticated sessions and are redacted and capped before model processing.

Optional backend environment variables:

- `QA_ASSISTANT_ENABLED` (default `true`)
- `QA_ASSISTANT_MODEL_ENABLED` (default `true`)
- `QA_ASSISTANT_MODEL` (defaults to `QA_MODEL`)
- `QA_ASSISTANT_MAX_HISTORY` (default `8`, maximum `20`)
- `QA_ASSISTANT_MAX_TRANSCRIPT_CHARS` (default `4000`, maximum `12000`)

Model credentials remain backend-only through the existing provider configuration.
