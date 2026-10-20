# Full local Docker portal

Open http://127.0.0.1:5175/ for the complete portal. The standalone Transfer QA page remains at /transfer-preview.html.

The `qa-ui-dev` Compose project runs the React frontend, the complete FastAPI API, and a separate PostgreSQL database. It contains a consistent snapshot of the remote database and all 3,267 recording files copied on October 20, 2026. Local edits reload through Vite and Uvicorn polling; no commit or GitHub push is needed. Data changes affect only this local copy. Existing unrelated Docker containers and production services are unchanged. Ingestion and synchronization workers are not started.

The frontend mounts its source directory as a whole so Git file replacements are visible inside Docker. Vite needs this mount writable for its temporary configuration bundle; dependencies remain in a separate Docker volume. Its health check verifies both the frontend page and the proxied backend `/health` endpoint. After frontend dependency changes, run `docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml exec frontend npm ci` and restart the frontend.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action start
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action status
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action logs
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action check
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action stop
```

Stop preserves the local database volume. Do not use `down -v` unless deliberately deleting the local database. Start uses the existing `ai-qa-app:local` backend image as its dependency base; the source itself is mounted from this checkout. Frontend dependencies have their own image. Changing dependencies requires rebuilding; changing Python/React source reloads automatically.

Private configuration, snapshot, and recordings are stored under ignored `artifacts/local-dev/`. Never commit that directory. Compose explicitly overrides DATABASE_URL to the isolated `database` container, and `api.local_dev` refuses any other database hostname. The full API runs normal schema initialization against this copy only. Existing dashboard authentication is preserved. Use the existing portal login if prompted.

Speech identification uses the existing pyannote/WhisperX service on 192.168.10.185 through the verified SSH tunnel on local port 8508. It remains a remote integration. Configured AI providers also remain external and may charge for user-triggered summaries/grades. No model requests are triggered by startup. Cached speaker previews have their own Docker state volume and do not overwrite saved transcripts or grades.

The transfer projection and approved contract are copied from the deployed service so counters are computed against the local database. Backend API is available at http://127.0.0.1:8507/health; the frontend proxies API requests internally to that container. Only loopback ports are published.

Create a separate `codex/` branch from current `origin/main` for each feature, bug fix, or other change. Push that branch and open a draft pull request. Merge into `main` and deploy the approved revision to `192.168.10.185` only with explicit approval.

The bottom of each open evaluation has an overall score evaluation box. Local score overrides require no credentials, accept scores from 0 to 100, and require an explanation. Original, previous, and final numeric scores and every change are preserved in the local database. The route is registered only by api.local_dev; production authentication is unchanged. Pass/fail decisions and criterion results are separate from the numeric override. Stale submissions are rejected instead of overwriting another review.

Speaker identification runs separately from the reloadable API and saves status on the state volume. Transfer transcripts and the evaluation drawer use the same completed preview. A customer identity can be bound through a source-matched name question and affirmative response from a distinct acoustic voice, even when a transfer introduces a third voice. Unconfirmed voices remain unassigned.
