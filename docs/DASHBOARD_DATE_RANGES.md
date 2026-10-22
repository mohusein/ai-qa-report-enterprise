# Dashboard date ranges

The 7-, 30-, and 90-day presets include today and use local calendar dates.
An empty range does not imply that older evaluated calls are missing.

The dashboard API returns `available_date_range` for evaluated XFER calls matching
all non-date filters (including search). Invalid or missing dates are excluded
from coverage. With no dated matching calls the value is null.

The UI displays the selected dates and available evaluation dates. Empty results
with known coverage offer explicit Latest available 7 days and Latest available
30 days actions, ending on the latest matching call date. These actions preserve
other filters. Calendar presets retain their normal meaning.

Validation: dashboard UI regression suite, API coverage/filter regression tests,
production frontend build, frontend-only Docker build and loopback browser checks.
The October 22 preview dataset ends September 16: calendar 7/30 days are empty;
latest available 7 days (September 10–16) returns 786 Blue evaluations.
