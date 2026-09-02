# xAI Speech-to-Text deployment

This integration is backend-only. Never place `XAI_API_KEY` in source, frontend
code, Compose YAML, command arguments, or logs.

## Privacy gate

Before enabling xAI, the company data owner must approve sending call audio and
PII to xAI. Record the approver, date, scope, and applicable agreement in the
company's compliance system. Do not place that approval record or customer data
in Git.

xAI documents 30-day encrypted audit retention by default and says API inputs
and outputs are not used for training without explicit permission. Zero Data
Retention (ZDR), where available, is enabled at team level in the xAI Console.
Confirm the account setting before the controlled recording. The worker stores
the `x-zero-data-retention` response indicator for verification. If the account
agreement or Console does not show an approved retention setting, stop.

## Protected configuration

On `.185`, from the authoritative `compose.yaml` project directory, run
`python configure_xai.py` in an interactive protected terminal. Paste the
replacement key only at its hidden prompt. The script writes `.env.destination`
and applies mode `0600`. Confirm the file is ignored by Git and verify its mode
without printing its contents.

Environment-variable names are documented in `env.example`. Keep the existing
grading variables unchanged.

## Controlled rollout

1. Back up source and `.env.destination` to a protected, access-controlled path.
2. Leave `.68` ingestion and continuous `.185` ingestion stopped.
3. Build with the authoritative `compose.yaml`; do not use `docker compose down`
   and do not remove volumes.
4. Recreate only `qa-worker` when the web image/schema initialization does not
   need updating. This change adds database columns, so run the normal database
   initialization once before the worker is enabled.
5. Select one approved, non-sensitive MP3/WAV and process it once.
6. Verify transcript text, duration, word timestamps, evidence playback links,
   grading, agent correlation, dashboard rendering, request reference, and the
   ZDR indicator. Confirm one completed ingestion row and one evaluation.
7. Compare against the prior transcription result without placing either
   transcript in logs or deployment reports.
8. Enable continuous processing only after the controlled test passes.

The application prevents completed rows from being claimed again and recovers
stale `processing` rows as `retryable_failed`. A network timeout can be
ambiguous: xAI may have accepted the audio even if its response was lost. The
xAI batch STT documentation does not currently describe an idempotency-key
contract, so billing exactly once across an ambiguous network failure cannot be
guaranteed by the client. Review account usage/request references before
manually retrying such a controlled call.

Batch STT is currently listed at $0.10 per audio hour. Estimated cost is
`completed xAI audio seconds / 3600 * $0.10`; verify current pricing before a
production rollout.
