"""Audited numeric score overrides for the isolated local review portal."""
import math
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from db import get_connection, utc_now


class ScoreChange(BaseModel):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    reason: str = Field(min_length=3, max_length=2000)
    revision: int = Field(ge=0, strict=True)

    @field_validator('score', mode='before')
    @classmethod
    def numeric(cls, value):
        if isinstance(value, bool) or not isinstance(value, (float, int)):
            raise ValueError('Enter a numeric score from 0 to 100.')
        return value

    @field_validator('reason')
    @classmethod
    def meaningful(cls, value):
        if len(value.strip()) < 3:
            raise ValueError('Explain the score change.')
        return value.strip()


def initialize():
    conn = get_connection()
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS EvaluationScoreChanges (
            change_id TEXT PRIMARY KEY, evaluation_id INTEGER NOT NULL,
            revision INTEGER NOT NULL, original_score REAL, previous_score REAL,
            revised_score REAL NOT NULL, reason TEXT NOT NULL, changed_at TEXT NOT NULL,
            identity_verified INTEGER NOT NULL DEFAULT 0,
            UNIQUE(evaluation_id,revision))''')
        conn.commit()
    finally:
        conn.close()


def score_state(conn, evaluation_id):
    row = conn.execute('SELECT agent_name,qa_score FROM CallEvaluations WHERE evaluation_id=?', (evaluation_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Evaluation not found.')
    history = [dict(r) for r in conn.execute('SELECT * FROM EvaluationScoreChanges WHERE evaluation_id=? ORDER BY revision', (evaluation_id,)).fetchall()]
    return {'agent_name': row['agent_name'], 'original_score': history[0]['original_score'] if history else row['qa_score'],
            'final_score': row['qa_score'], 'previous_score': history[-1]['previous_score'] if history else row['qa_score'],
            'revision': history[-1]['revision'] if history else 0, 'history': history}


def save_score(conn, evaluation_id, body):
    if getattr(conn, 'backend', '') == 'postgres':
        conn.execute('SELECT evaluation_id FROM CallEvaluations WHERE evaluation_id=? FOR UPDATE', (evaluation_id,))
    state = score_state(conn, evaluation_id)
    if body.revision != state['revision']:
        raise HTTPException(409, 'This score changed in another review. Refresh before saving.')
    if state['final_score'] is not None and math.isclose(float(state['final_score']), body.score, abs_tol=0.000001):
        raise HTTPException(422, 'Enter a score different from the current score.')
    conn.execute('''INSERT INTO EvaluationScoreChanges
        (change_id,evaluation_id,revision,original_score,previous_score,revised_score,reason,changed_at)
        VALUES (?,?,?,?,?,?,?,?)''', (str(uuid4()), evaluation_id, state['revision']+1,
        state['original_score'], state['final_score'], body.score, body.reason, utc_now()))
    conn.execute('UPDATE CallEvaluations SET automated_score=COALESCE(automated_score,qa_score),qa_score=? WHERE evaluation_id=?', (body.score,evaluation_id))
    return score_state(conn,evaluation_id)


router = APIRouter(prefix='/api/v1/evaluations')


@router.get('/{evaluation_id}/score-review')
def read_score(evaluation_id: int):
    conn = get_connection()
    try:
        return score_state(conn, evaluation_id)
    finally:
        conn.close()


@router.post('/{evaluation_id}/score-review')
def change_score(evaluation_id: int, body: ScoreChange, request: Request):
    if request.headers.get('origin') != str(request.base_url).rstrip('/'):
        raise HTTPException(403, 'Save the score from the local portal.')
    conn = get_connection()
    try:
        result = save_score(conn,evaluation_id,body)
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
