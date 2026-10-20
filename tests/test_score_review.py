import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import score_review
from db import DatabaseConnection


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / 'reviews.db'
    def connect():
        raw = sqlite3.connect(path, check_same_thread=False)
        raw.row_factory = sqlite3.Row
        return DatabaseConnection(raw, 'sqlite')
    monkeypatch.setattr(score_review, 'get_connection', connect)
    conn = connect()
    conn.execute('CREATE TABLE CallEvaluations (evaluation_id INTEGER PRIMARY KEY,agent_name TEXT,qa_score REAL,automated_score REAL)')
    conn.execute("INSERT INTO CallEvaluations VALUES (1,'Example agent',62,62)")
    conn.commit(); conn.close()
    score_review.initialize()
    app = FastAPI(); app.include_router(score_review.router)
    return TestClient(app)


def save(client, score=80, revision=0, reason='Reviewed recording evidence'):
    return client.post('/api/v1/evaluations/1/score-review', json={'score':score,'reason':reason,'revision':revision}, headers={'Origin':'http://testserver'})


def test_anonymous_score_change_preserves_before_after_and_history(client):
    first = save(client)
    assert first.status_code == 200
    assert first.json()['original_score'] == 62
    assert first.json()['previous_score'] == 62
    assert first.json()['final_score'] == 80
    second = save(client,90,1)
    assert second.status_code == 200
    state = client.get('/api/v1/evaluations/1/score-review').json()
    assert (state['original_score'],state['previous_score'],state['final_score']) == (62,80,90)
    assert len(state['history']) == 2
    assert state['history'][0]['identity_verified'] == 0


@pytest.mark.parametrize('score',[-1,101,True,'80'])
def test_invalid_scores_do_not_change_saved_score(client,score):
    assert save(client,score).status_code == 422
    assert client.get('/api/v1/evaluations/1/score-review').json()['final_score'] == 62


def test_stale_review_cannot_overwrite_another_change(client):
    assert save(client).status_code == 200
    assert save(client,90,0).status_code == 409
    assert client.get('/api/v1/evaluations/1/score-review').json()['final_score'] == 80


def test_cross_origin_and_missing_reason_are_rejected(client):
    assert client.post('/api/v1/evaluations/1/score-review', json={'score':90,'reason':'review','revision':0},headers={'Origin':'https://elsewhere.example'}).status_code == 403
    assert save(client,reason='  ').status_code == 422


def test_unchanged_score_does_not_create_history(client):
    assert save(client,62).status_code == 422
    assert client.get('/api/v1/evaluations/1/score-review').json()['history'] == []
