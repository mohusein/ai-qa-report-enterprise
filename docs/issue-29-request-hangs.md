# QA portal request hangs (#29)

GitHub #29 is an issue, not a pull request. It reports intermittent slow loads
without a specific action or timed reproduction.

The shared frontend API client previously waited indefinitely for both fetch
and response JSON. A stalled request could leave dashboard, calls, transcript,
or analysis controls loading until the page was reloaded.

The client now bounds reads to 30 seconds and mutations to 180 seconds. The
deadline includes response body consumption. Timeout errors state the elapsed
limit and explain that the server may still be processing the request. No
automatic retry is performed, particularly for paid analysis or saved reviews.
Caller cancellation is preserved so navigating away still suppresses obsolete
results. An explicit per-request timeout override is available.

Validation on the loopback Docker preview, 2026-10-20:

| Request | Status | Duration |
| --- | --- | --- |
| `/` | 200 | 188 ms |
| `/health` | 200 | 27 ms |
| `/api/v1/auth/me` | 200 | 6 ms |
| `/api/v1/dashboard/filter-options` | 200 | 454 ms |

These healthy requests do not reproduce the original intermittent server
slowdown. Regression tests deliberately stall fetch and response JSON, verify
timeouts release the request, preserve cancellation, and allow subsequent loads.
The original server-side cause remains unconfirmed. If a slow request recurs,
capture its action, URL path (without private search values), duration, response
status, and matching server logs before changing backend query/model limits.
