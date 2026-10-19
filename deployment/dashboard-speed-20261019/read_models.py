"""Derived read-model caches only; never alter source grades or decisions."""
from copy import deepcopy
from functools import lru_cache, wraps
import gzip
import threading
import time


def normalized_snapshot(loader, raw_snapshot):
    """Reuse normalization without extending the existing raw snapshot expiry."""
    lock = threading.RLock()
    generation = None
    value = None

    @wraps(loader)
    def get():
        nonlocal generation, value
        with lock:
            # Holding a reference prevents an old list's identity being reused.
            if value is None or generation is not raw_snapshot._value or time.monotonic() >= raw_snapshot._expires:
                loaded = loader()
                generation = raw_snapshot._value
                value = loaded
            return deepcopy(value)
    return get


def scorecard_summary(original, maxsize=16):
    """Memoize the unchanged summary over its exact, ordered grading inputs."""
    lock = threading.RLock()

    @lru_cache(maxsize=maxsize)
    def calculate(grades):
        return original([{'grading_json': grade} for grade in grades])

    @wraps(original)
    def summary(rows):
        grades = tuple(row.get('grading_json') for row in rows)
        with lock:
            return deepcopy(calculate(grades))
    summary.cache_clear = calculate.cache_clear
    return summary


class VersionedTransferSnapshot:
    """Ephemeral projection cache checked against every source row version.

    The caller supplies the existing REPEATABLE READ READ ONLY connection.
    There is no time-only stale-response window and no persisted record copy.
    """
    TABLES = (
        ('callevaluations', 'evaluation_id', False),
        ('ingestedrecordings', 'ingestion_id', False),
        ('qaadjudicationevidence', 'evaluation_id', True),
        ('qatransferfinaldecisions', 'evaluation_id', True),
    )

    def __init__(self):
        self.lock = threading.RLock()
        self.token = None
        self.value = None
        self.rendered = {}

    def generation(self, conn):
        parts = []
        for table, key, optional in self.TABLES:
            if optional and not conn.execute("SELECT to_regclass('public." + table + "') AS present").fetchone()['present']:
                parts.append((table, None))
                continue
            # Fixed identifiers only. No user input enters this statement.
            row = conn.execute(
                "SELECT count(*) AS rows, md5(COALESCE(string_agg(" + key +
                "::text || ':' || xmin::text || ':' || ctid::text, ',' ORDER BY " + key +
                "), '')) AS token FROM " + table
            ).fetchone()
            parts.append((table, row['rows'], row['token']))
        return tuple(parts)

    def get(self, conn, loader):
        with self.lock:
            token = self.generation(conn)
            if self.value is None or self.token != token:
                value = loader(conn)
                self.value, self.token = value, token
                self.rendered = {}
            return deepcopy(self.value)

    def render(self, conn, loader, kind, renderer, compressed=False):
        """Reuse immutable encoded output; authorization still runs per request."""
        with self.lock:
            token = self.generation(conn)
            if self.value is None or self.token != token:
                value = loader(conn)
                self.value, self.token, self.rendered = value, token, {}
            if kind not in self.rendered:
                body = renderer(self.value)
                if not isinstance(body, bytes):
                    raise TypeError('Cached render must be immutable bytes')
                self.rendered[kind] = body
            if compressed:
                key = kind + '-gzip'
                if key not in self.rendered:
                    self.rendered[key] = gzip.compress(self.rendered[kind], compresslevel=3, mtime=0)
                return self.rendered[key]
            return self.rendered[kind]


def accepts_gzip(header):
    preferences = {}
    for item in header.lower().split(','):
        parts = [p.strip() for p in item.split(';')]
        quality = 1.0
        for parameter in parts[1:]:
            if parameter.startswith('q='):
                try: quality = float(parameter[2:])
                except ValueError: quality = 0.0
        preferences[parts[0]] = quality
    return preferences.get('gzip', preferences.get('*', 0)) > 0
