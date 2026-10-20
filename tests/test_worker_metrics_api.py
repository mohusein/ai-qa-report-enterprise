from fastapi.testclient import TestClient
from api import main


def test_worker_metrics_route_returns_persisted_snapshots(monkeypatch):
    snapshots = [{'worker_id': 'worker-one', 'metrics': {}}]
    monkeypatch.setattr(main, 'fetch_worker_metrics_snapshots', lambda: snapshots)
    main.app.dependency_overrides[main.require_dashboard_access] = lambda: None
    try:
        response = TestClient(main.app).get('/api/v1/worker/metrics')
        assert response.status_code == 200
        assert response.json() == {'workers': snapshots}
        assert len([r for r in main.app.routes if getattr(r, 'path', None) == '/api/v1/worker/metrics' and 'GET' in r.methods]) == 1
    finally:
        main.app.dependency_overrides.clear()

