# Dashboard access

The internal deployment sets `DASHBOARD_AUTH_ENABLED=false`. Overview, calls,
recording details, masked search results, reports, transcript evidence, and audio
playback are then available without a dashboard session.

Mutation and operations endpoints remain authenticated, including ingestion
retry/upload, connector synchronization, dialer connection inspection, bulk
regrading, and manual Pass/Fail review. Manual reviews additionally require a
named reviewer session and continue to create an audit record.

Set `DASHBOARD_AUTH_ENABLED=true` in the protected deployment environment and
recreate `qa-web` to restore login-required access for read-only pages. Never put
password hashes, session secrets, API keys, or database credentials in Compose or
Git-tracked files.
