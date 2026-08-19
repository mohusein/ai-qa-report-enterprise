# Phase 1 transfer-call QA changes

## Debt calibration replacement (2026-08-18)

- BLUE now uses the Consumer Relief Group `DEBT` type-29 calibration.
- The former Bye Bye Bills / `REDEBT` criteria are retired.
- Conditional grading follows current-enrollment, provider-comparison,
  debt-amount, payment-status, months-behind, income, and email branches.
- Consumer Relief Group and type 29 are reliable DEBT classification signals.

- VICIdial ingestion now selects `XFER` and configurable transfer statuses from
  `vicidial_agent_log`, `vicidial_log`, and `vicidial_closer_log`.
- Calls are deduplicated by source system, `lead_id`, and `uniqueid`.
- Recordings are matched by `lead_id` + `uniqueid`, with `closecallid` fallback.
- Boberdoo is not required to ingest, transcribe, or grade a transferred call.
- Campaign allow/exclude lists and recording URL rewrites are environment-driven.
- `IDR` and `IDRDEBT` are excluded from this new Phase 1 grading path.
- Program grading uses categorical outcomes; no numeric score is invented.
- The React call ledger now shows source system, source table, campaign,
  transfer status, lead/call identity, agent group, and program metadata.
- Manual uploads are disabled by default. A scheduled VICIdial sync service now
  discovers and downloads recordings directly from the dialer every two minutes.

## Enterprise dashboard

The React command center uses the authenticated backend for all database access.
Its sidebar filters dialer, campaign, client, team, agent, result, date range,
and free-text search. Dependent options are rebuilt from matching stored
metadata. The dashboard exposes totals, pass/fail/review/hangup rates, trends,
client/campaign/dialer/agent/team breakdowns, and calibration usage. When no
records match, the UI displays labeled demo data instead of suggesting it is
production data.

The recordings table opens the review drawer with playback, transcript
download, criterion evidence, metadata, calibration version, and review
controls. `Unmapped Client` and low-confidence records stay visible for review.

Phase One IDR behavior is controlled by `ENABLE_PHASE_ONE_IDR=false`. The
legacy IDR engine remains in the codebase but is not automatically graded while
the flag is disabled. Non-IDR calibration selection prefers database/script
metadata (`SRC`, `TYPE`, campaign, list, source, or vendor lead code) and uses
transcript vocabulary only as a fallback. Active programs are VA/ICONIC,
Magnolia (`SRC=Magnolia`, `TYPE=37`), and Consumer Relief Group Debt
(`SRC=DEBT`, `TYPE=29`).

The new API routes are `/api/v1/dashboard`,
`/api/v1/dashboard/filter-options`, and the existing paginated
`/api/v1/calls` with the same filter parameters. Database credentials and
recording-server secrets remain backend-only environment variables.

## Configuration

Copy the new VICIdial values from `.env.example` into the deployed `.env`.
Confirm whether `XFRENA` should remain in `VICIDIAL_TRANSFER_STATUSES` before
production rollout. Use a database account with `SELECT` access only.

The archive intentionally excludes local secrets, databases, recordings,
installed dependencies, logs, and Git internals. Reinstall Python and frontend
dependencies from `requirements.txt` and `frontend/package-lock.json`.
