# Transfer QA development workspace

Branch: `frontend`. Development changes are committed on this branch and reviewed through a draft pull request. Main and production are not changed by preview work.

Open the Docker preview at http://127.0.0.1:5175/transfer-preview.html. The page now uses actual QA call records with explicit lead ID, evaluation ID, agent, campaign, dialer, disposition, and saved result labels. Reviewer permissions are checked using the existing QA session; the standalone page does not display a username/password form.

Search has three independent fields: Lead ID, Agent, and Campaign. Any field works alone; multiple fields combine with AND. Lead IDs must contain digits only. Agent accepts a partial name or username; Campaign accepts a partial campaign name/ID, case insensitive. Each field permits up to 100 characters and rejects control characters. Errors appear beside their fields and prevent invalid requests; API validation also rejects malformed inputs. Clear all resets values, errors, selection, pagination, and results. Searches time out after 20 seconds with a retry message. Call ID was removed from the page. Server filtering still runs before pagination at `/api/v1/transfer-workspace/calls`.

## Isolation

The local Docker frontend proxies through an SSH tunnel on loopback 8506 to a separate server container, `qa-transfer-ui-dev`, on loopback 8512. The service uses the deployed QA image and existing authentication. Its database connections enforce `default_transaction_read_only=on`; audio mounts and container root are read-only. No worker or main API startup migrations run. Summary and grading requests call the configured QA model and return unsaved results. They may incur model charges. Existing saved grades and reviewer decisions are preserved.

Release files: `/home/itadmin/qa-report-git/deploy/transfer-ui-dev-20261020`. The current transcript reader is included as `transfer_grouping.py`: the older deployed grouping implementation writes cached timelines during reads, so it is unsuitable for this service. The current reader computes the timeline in memory.

Production frontend files, nginx routes, ingestion workers, and regrade services are unchanged by this development setup. The finalized report remains in the main app; the standalone development page only shows the interactive call workspace.

## Docker lifecycle

The preview container is `qa-ui-dev-frontend-1`, bound only to loopback port 5175. Source edits refresh automatically through read-only bind mounts and Vite polling. Dependencies are installed in the image, separate from Windows node_modules. No production secrets or backend source are sent in this frontend-only build context. Existing local application containers are left running.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action start
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action status
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action check
powershell -ExecutionPolicy Bypass -File scripts/ui-preview.ps1 -Action stop
```

Use `logs` to inspect the container. Compose uses `deploy/ui-preview.defaults`, so it never parses the production .env. Keep the current SSH development tunnel running; restart it as below if needed. API/model changes must also be updated in the isolated server service before they can be tested; frontend edits reload immediately.

GitHub workflow **UI preview checks** builds the frontend, runs the UI and API regression checks, builds the Docker image, and checks the preview HTML. The existing broader Tests workflow also continues to run. Development uses a draft PR; merging main and deploying production require explicit user approval. Repository access has push/pull permissions but no admin permission, so branch protection settings cannot be changed by this account.

## Development connection

The preview and tunnel are running. If restarting, establish the SSH tunnel with the existing SSH account/agent, then run the frontend:

```powershell
ssh -N -L 127.0.0.1:8506:127.0.0.1:8512 itadmin@192.168.10.185
```

In another terminal:

```powershell
$env:VITE_API_PROXY_TARGET = 'http://127.0.0.1:8506'
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

`scripts/start-transfer-ui-preview.ps1` can start the Python SSH tunnel using an existing SSH key/agent or a process-provided `QA_PREVIEW_SSH_PASSWORD`. It does not persist the password. The old synthetic fixture API remains solely for offline UI development; it is not used by the current preview.

## Validation

Actual call lookup, complete transcript retrieval/download, and audio range requests were verified for evaluation 4407. Unauthenticated model requests return 401. Database health reports read-only access. With explicit user approval, evaluation 4407 was sent to OpenAI gpt-5.4-mini: summary returned HTTP 200 (1,459 characters); grade returned HTTP 200 with 18 criteria and REVIEW_REQUIRED. A hash of the saved evaluation before/after matched. No saved decision changed.

```powershell
npm.cmd --prefix frontend run build
.venv/Scripts/python.exe -m pytest tests/test_transfer_workspace.py
node --test tests/transfer_ui.test.cjs tests/regrade_ui.test.cjs
```

## Transfer counter cards

Pass, Fail, Transfers, and Call-bound transfer records are shown above the search fields. These are global transfer-report totals, not general QA grades or filtered search counts. The compact authenticated-access endpoint `/api/v1/transfer-workspace/summary` reads the existing authoritative report using `TRANSFER_QA_REPORT_URL`, caches only its four counts for 30 seconds, and shows a visible retry message instead of fake zeros on failure. The isolated runtime points this setting at the existing internal transfer report container.

Transfer tooltips appear on hover or keyboard focus over cards, fields, and controls, with no question-mark badges. Escape dismisses them. Summary/grading help includes the configured model-charge and unsaved-result behavior.

Selecting a summary card loads its corresponding call list with an active card highlight. Card selection resets text searches and pagination; subsequent searches narrow the selected category. Clear all and Transfers restore the complete XFER list. Pass/Fail membership comes from the authoritative report decisions, and call-bound membership uses its authoritative_xfer flag; membership counts must agree with the card totals before results are returned. Transfer outcomes are labeled separately from saved general QA outcomes.

Transcript timestamps are clickable audio seek controls. They display the combined call timeline but seek using the segment recording ingestion ID and local recording_start_seconds. The matching segment highlights on audio time updates. Seeking waits for metadata when necessary, pauses other recordings, and reports missing audio/playback errors. Calls without stored segments retain the plain transcript fallback.
