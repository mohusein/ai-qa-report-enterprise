import sqlite3
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from api.dashboard_performance import DashboardSnapshot, optimize_dashboard_sql
from api import dashboard_performance

SQL = '''SELECT e.evaluation_id, r.ingestion_id, r.metadata_json,
    (SELECT COUNT(*) FROM IngestedRecordings r3
     WHERE r3.call_group_id=e.call_group_id) AS recording_count
    FROM CallEvaluations e
    LEFT JOIN IngestedRecordings r ON r.call_group_id=e.call_group_id
    WHERE r.ingestion_id IS NULL OR r.ingestion_id=(
      SELECT MIN(r2.ingestion_id) FROM IngestedRecordings r2
      WHERE r2.call_group_id=e.call_group_id
    ) ORDER BY e.evaluation_id'''


def test_grouped_query_preserves_results_and_first_recording():
    connection = sqlite3.connect(':memory:')
    connection.executescript('''
        CREATE TABLE CallEvaluations (evaluation_id INTEGER, call_group_id TEXT);
        CREATE TABLE IngestedRecordings (ingestion_id INTEGER, call_group_id TEXT, metadata_json TEXT);
        INSERT INTO CallEvaluations VALUES (1,'multi'), (2,'single'), (3,NULL), (4,'missing'), (5,'');
        INSERT INTO IngestedRecordings VALUES (8,'multi','later'), (2,'multi','first'),
        (10,'multi','last'), (12,'single','only'), (13,NULL,'unlinked'), (14,'','empty group');
    ''')
    try:
        original = connection.execute(SQL).fetchall()
        optimized = connection.execute(optimize_dashboard_sql(SQL)).fetchall()
        assert optimized == original
        assert optimized[0] == (1, 2, 'first', 3)
    finally:
        connection.close()


def test_snapshot_coalesces_concurrent_loads_and_protects_cached_rows():
    snapshot = DashboardSnapshot()
    calls = []
    entered = threading.Event()
    release = threading.Event()

    def load():
        calls.append(1)
        entered.set()
        assert release.wait(3)
        return [{'name': 'original'}]

    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(snapshot.get, 'query', load)
        assert entered.wait(3)
        second = pool.submit(snapshot.get, 'query', load)
        third = pool.submit(snapshot.get, 'query', load)
        release.set()
        results = [task.result() for task in [first, second, third]]
    assert len(calls) == 1
    results[0][0]['name'] = 'changed'
    assert snapshot.get('query', load) == [{'name': 'original'}]


def test_snapshot_expires_and_does_not_cache_failures(monkeypatch):
    now = [0]
    monkeypatch.setattr('api.dashboard_performance.time.monotonic', lambda: now[0])
    snapshot = DashboardSnapshot(ttl_seconds=5)
    assert snapshot.get('query', lambda: [1]) == [1]
    now[0] = 6
    with pytest.raises(ValueError):
        snapshot.get('query', lambda: (_ for _ in ()).throw(ValueError('failed')))
    assert snapshot.get('query', lambda: [2]) == [2]
    snapshot.clear()
    assert snapshot.get('query', lambda: [3]) == [3]


def test_grade_cache_loads_only_changed_versions_and_drops_deleted_rows(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql://test')
    monkeypatch.setattr(dashboard_performance, 'dashboard_snapshot', DashboardSnapshot(ttl_seconds=0))
    monkeypatch.setattr(dashboard_performance, '_grading_cache', {})
    version = ['1']
    status = ['pass']
    deleted = [False]
    transferred = []

    def fetch(sql, params):
        known = json.loads(params[0])
        if deleted[0]:
            return []
        raw = None
        if known.get('1') != version[0]:
            transferred.append(version[0])
            raw = json.dumps({'transcript': 'private evidence', 'criteria': [
                {'criterion_id': 'greeting', 'status': status[0], 'evidence': 'private quote'}]})
        return [{'evaluation_id': 1, '_grading_version': version[0], 'grading_json': raw}]

    first = dashboard_performance.fetch_dashboard_records(fetch, SQL)
    second = dashboard_performance.fetch_dashboard_records(fetch, SQL)
    assert first == second
    assert transferred == ['1']
    assert 'private' not in first[0]['grading_json']
    version[0], status[0] = '2', 'fail'
    third = dashboard_performance.fetch_dashboard_records(fetch, SQL)
    assert json.loads(third[0]['grading_json'])['criteria'][0]['status'] == 'fail'
    assert transferred == ['1', '2']
    deleted[0] = True
    assert dashboard_performance.fetch_dashboard_records(fetch, SQL) == []
    assert dashboard_performance._grading_cache == {}
