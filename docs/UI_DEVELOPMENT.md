# Transfer QA development workspace

Branch: `ui-dev`. Work remains local and uncommitted; the production frontend has not been deployed.

Open http://127.0.0.1:5174/transfer-preview.html. The page now uses actual QA call records with explicit lead ID, evaluation ID, agent, campaign, dialer, disposition, and saved result labels. Sign in using the existing QA dashboard reviewer account to generate summaries and transfer grades.

Search has four independent fields: Lead ID, Agent, Campaign, and Call ID. Any field works on its own; multiple populated fields are combined with AND. Lead ID is an exact match. Agent accepts a partial name or username; Campaign accepts a partial campaign name/ID (case insensitive). Call ID accepts the exact call/group UUID, evaluation ID, source call ID, or recording ID. Clear all empties every field, clears the selected call, resets pagination, and reloads all XFER calls. Search runs on the server before pagination using `/api/v1/transfer-workspace/calls`; it does not search transcript text or unrelated metadata values. Grouped calls appear once.

## Isolation

The local Vite frontend proxies through an SSH tunnel on loopback 8506 to a separate server container, `qa-transfer-ui-dev`, on loopback 8512. The service uses the deployed QA image and existing authentication. Its database connections enforce `default_transaction_read_only=on`; audio mounts and container root are read-only. No worker or main API startup migrations run. Summary and grading requests call the configured QA model and return unsaved results. They may incur model charges. Existing saved grades and reviewer decisions are preserved.

Release files: `/home/itadmin/qa-report-git/deploy/transfer-ui-dev-20261020`. The current transcript reader is included as `transfer_grouping.py`: the older deployed grouping implementation writes cached timelines during reads, so it is unsuitable for this service. The current reader computes the timeline in memory.

Production frontend files, nginx routes, ingestion workers, and regrade services are unchanged by this development setup. The finalized report remains in the main app; the standalone development page only shows the interactive call workspace.

## Starting locally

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
