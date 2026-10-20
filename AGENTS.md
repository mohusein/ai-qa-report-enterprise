# Development lifecycle

- Keep `main` unchanged while implementing or testing work. Use `frontend` for the current UI work; use a separate development branch for other changes.
- Preserve existing local work before switching, merging, or rebasing. Bring the latest `origin/main` into the development branch and resolve conflicts there.
- Preview UI changes with `compose.ui-dev.yaml`. Bind the preview to loopback; keep its API connection on the read-only QA development service. Do not start ingestion workers for UI testing.
- Run the frontend production build, relevant UI/API tests, and Docker preview checks before publishing development changes.
- Commit and push development work to its branch, then use a draft pull request for review. Do not merge into `main` or deploy the production UI without the user's explicit approval of that step.
- Never commit credentials, transcripts, recordings, databases, or private runtime artifacts. Docker UI builds must use the frontend-only build context.
