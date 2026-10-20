# Development lifecycle

- Keep `main` unchanged while implementing or testing work. Every feature, bug fix, and other change must have its own `codex/` branch created from current `origin/main`, including UI work.
- Preserve existing local work before switching, merging, or rebasing. Bring the latest `origin/main` into the development branch and resolve conflicts there.
- Preview UI changes with `compose.ui-dev.yaml`. Bind the preview to loopback; keep its API connection on the read-only QA development service. Do not start ingestion workers for UI testing.
- Run the frontend production build, relevant UI/API tests, and Docker preview checks before publishing development changes.
- Commit and push development work to its branch, then use a draft pull request for review. Do not merge into `main` or deploy the production UI without the user's explicit approval of that step.
- Merge approved changes back into `main` through their pull requests. Deploy the approved `main` revision to `192.168.10.185` only after explicit deployment approval; record the revision and rollback target.
- Never commit credentials, transcripts, recordings, databases, or private runtime artifacts. Docker UI builds must use the frontend-only build context.
