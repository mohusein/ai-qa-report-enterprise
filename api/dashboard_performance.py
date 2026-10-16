"""Share a short-lived dashboard snapshot and aggregate recording groups once."""
from copy import deepcopy
import json
import os
import re
import threading
import time


def optimize_dashboard_sql(sql: str, compact_grading: bool = False) -> str:
    count = r'\(SELECT\s+COUNT\(\*\)\s+FROM\s+IngestedRecordings\s+r3\s+WHERE\s+r3\.call_group_id=e\.call_group_id\)'
    join = (r'LEFT JOIN IngestedRecordings r ON r\.call_group_id=e\.call_group_id\s+'
            r'WHERE r\.ingestion_id IS NULL OR r\.ingestion_id=\(\s*'
            r'SELECT MIN\(r2\.ingestion_id\) FROM IngestedRecordings r2\s+'
            r'WHERE r2\.call_group_id=e\.call_group_id\s*\)')
    updated, counts = re.subn(count, 'COALESCE(grouped.recording_count, 0)', sql)
    updated, joins = re.subn(join,
        'LEFT JOIN recording_groups grouped ON grouped.call_group_id=e.call_group_id '
        'LEFT JOIN IngestedRecordings r ON r.ingestion_id=grouped.first_ingestion_id', updated)
    if counts != 1 or joins != 1:
        raise ValueError('Unrecognized dashboard query shape')
    if compact_grading:
        # PostgreSQL row versions invalidate cached criteria on every update.
        # The small version map prevents unchanged 100KB+ grading blobs crossing
        # the database connection; no grading records or schema are modified.
        updated = updated.replace('e.grading_json',
            'CASE WHEN (?::jsonb ->> e.evaluation_id::text) = e.xmin::text '
            'THEN NULL ELSE e.grading_json END AS grading_json, e.xmin::text AS _grading_version', 1)
    return ('WITH recording_groups AS (SELECT call_group_id, MIN(ingestion_id) AS first_ingestion_id, '
            'COUNT(*) AS recording_count FROM IngestedRecordings WHERE call_group_id IS NOT NULL '
            'GROUP BY call_group_id) ' + updated)


class DashboardSnapshot:
    def __init__(self, ttl_seconds: float = 5):
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._key = None
        self._value = None
        self._expires = 0

    def get(self, key, loader):
        # A single loader serves simultaneous dashboard/filter requests.
        with self._lock:
            if key != self._key or self._value is None or time.monotonic() >= self._expires:
                value = loader()
                self._key, self._value = key, value
                self._expires = time.monotonic() + self.ttl_seconds
            # Database columns here are scalar values (JSON is stored as text).
            # Normalization only mutates the row dictionaries, not their values.
            return [row.copy() if isinstance(row, dict) else deepcopy(row) for row in self._value]

    def clear(self):
        with self._lock:
            self._key, self._value, self._expires = None, None, 0


dashboard_snapshot = DashboardSnapshot()
_grading_cache: dict[int, tuple[str, str]] = {}


def compact_criteria(raw):
    try:
        data = json.loads(raw or '{}')
    except (TypeError, ValueError):
        data = {}
    criteria = data.get('criteria', []) if isinstance(data, dict) else []
    fields = ('criterion_id', 'key', 'description', 'name', 'status')
    return json.dumps({'criteria': [
        {key: item[key] for key in fields if key in item}
        for item in criteria if isinstance(item, dict)
    ] if isinstance(criteria, list) else []}, separators=(',', ':'))


def fetch_dashboard_records(fetch_rows, sql):
    postgres = os.getenv('DATABASE_URL', '').startswith(('postgres://', 'postgresql://'))
    def load():
        if not postgres:
            return fetch_rows(optimize_dashboard_sql(sql))
        versions = {str(key): value[0] for key, value in _grading_cache.items()}
        rows = fetch_rows(optimize_dashboard_sql(sql, compact_grading=True),
                          (json.dumps(versions, separators=(',', ':')),))
        current_ids = set()
        for row in rows:
            identifier = row['evaluation_id']
            current_ids.add(identifier)
            version = row.pop('_grading_version')
            cached = _grading_cache.get(identifier)
            if cached is None or cached[0] != version:
                cached = (version, compact_criteria(row.get('grading_json')))
                _grading_cache[identifier] = cached
            row['grading_json'] = cached[1]
        for identifier in set(_grading_cache) - current_ids:
            del _grading_cache[identifier]
        return rows
    return dashboard_snapshot.get(sql, load)


def wrap_dashboard_fetch(fetch_rows):
    """Apply the same optimization to a deployed API without replacing its routes."""
    def fetch(sql, *args, **kwargs):
        if not args and not kwargs and all(marker in sql for marker in (
            'AS recording_count', 'SELECT MIN(r2.ingestion_id)', 'r3.call_group_id=e.call_group_id',
        )):
            return fetch_dashboard_records(fetch_rows, sql)
        return fetch_rows(sql, *args, **kwargs)
    return fetch
