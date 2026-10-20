import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.transfer_workspace import create_transfer_workspace_router


def make_client(loader=None, summarizer=None, grader=None, authorized=True):
    app = FastAPI()
    def reviewer():
        if not authorized:
            raise HTTPException(401, "Authentication required")
        return "reviewer"
    app.include_router(create_transfer_workspace_router(lambda: "viewer", reviewer,
        loader=loader or (lambda evaluation_id: ("complete transcript", {"timestamp_segments": [1]})),
        summarizer=summarizer or (lambda text: "Customer transferred to specialist."),
        grader=grader or (lambda text, metadata: {"overall_status": "REVIEW_REQUIRED", "score": None})))
    return TestClient(app)


def test_transcript_returns_complete_text():
    result = make_client().get('/api/v1/transfer-workspace/7/transcript')
    assert result.status_code == 200
    assert result.json()['text'] == 'complete transcript'


def test_search_rejects_invalid_fields_before_database_access():
    client = make_client()
    for params in [{'lead_id': 'abc'}, {'agent': 'a' * 101}, {'campaign': 'debt\nva'}]:
        assert client.get('/api/v1/transfer-workspace/calls', params=params).status_code == 422


def test_summary_uses_full_transcript():
    summary = Mock(return_value="summary")
    result = make_client(summarizer=summary).post('/api/v1/transfer-workspace/7/analyze', json={'action': 'summary'})
    assert result.status_code == 200
    summary.assert_called_once_with('complete transcript')
    assert result.json()['preview'] is True


def test_grading_returns_pipeline_result_without_recalculating_score():
    grade = {'overall_status': 'REVIEW_REQUIRED', 'score': None, 'criteria': [{'status': 'REVIEW_REQUIRED'}]}
    result = make_client(grader=lambda text, metadata: grade).post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'})
    assert result.json()['result'] == grade
    assert result.json()['preview'] is True


def test_analysis_requires_reviewer():
    result = make_client(authorized=False).post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'})
    assert result.status_code == 401


def test_rejects_cross_origin_and_invalid_action():
    client = make_client()
    assert client.post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'}, headers={'Origin': 'https://other.invalid'}).status_code == 403
    assert client.post('/api/v1/transfer-workspace/7/analyze', json={'action': 'delete'}).status_code == 422


def test_missing_transcript_does_not_call_model():
    model = Mock()
    def missing(evaluation_id):
        raise HTTPException(409, 'Transcript missing')
    result = make_client(loader=missing, grader=model).post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'})
    assert result.status_code == 409
    model.assert_not_called()


def test_failure_releases_call_for_retry():
    model = Mock(side_effect=[RuntimeError('model unavailable'), {'score': 80, 'overall_status': 'PASS'}])
    client = make_client(grader=model)
    assert client.post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'}).status_code == 502
    assert client.post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'}).status_code == 200


def test_duplicate_analysis_does_not_call_model_twice():
    entered, release = threading.Event(), threading.Event()
    def grade(text, metadata):
        entered.set()
        assert release.wait(5)
        return {'overall_status': 'PASS'}
    client = make_client(grader=grade)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(client.post, '/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'})
        assert entered.wait(5)
        try:
            assert client.post('/api/v1/transfer-workspace/7/analyze', json={'action': 'grade'}).status_code == 409
        finally:
            release.set()
        assert first.result().status_code == 200
