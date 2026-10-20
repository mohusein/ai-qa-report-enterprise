import pytest
from fastapi import HTTPException

import api.main as api
import db


def review_database(tmp_path, monkeypatch, *, disposition="XFER"):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "manual-review.db")
    db.init_db()
    conn = db.get_connection()
    now = db.utc_now()
    conn.execute(
        """INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,
           remote_modified_at,raw_disposition,metadata_json,discovered_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        ("vicidial_red", "remote", "call.wav", "group-review", 1, 1,
         disposition, "{}", now, now),
    )
    db.save_evaluation(conn, "call-review", {"call_group_id": "group-review"}, "Transcript", {
        "score": 89, "program": "VA", "loan_type": "VA",
        "overall_status": "PASS", "rubric_version": "test",
    })
    conn.execute(
        """UPDATE CallEvaluations SET overall_status='REVIEW_REQUIRED',final_result='REVIEW_REQUIRED',
           grading_status='REVIEW_REQUIRED',review_status='needs_review',review_required=1,
           automated_score=89,automated_result='PASS',decision_source='automatic'
           WHERE call_uuid='call-review'"""
    )
    conn.commit()
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_uuid='call-review'"
    ).fetchone()[0]
    return conn, evaluation_id


@pytest.mark.parametrize("decision", ["PASS", "FAIL"])
def test_authorized_manual_decision_is_saved_and_preserves_automation(tmp_path, monkeypatch, decision):
    conn, evaluation_id = review_database(tmp_path, monkeypatch)
    result = db.submit_review(conn, evaluation_id, "admin", decision, "Verified transcript evidence")
    row = conn.execute(
        """SELECT qa_score,automated_score,automated_result,final_result,overall_status,
                  review_required,reviewed,review_status,reviewed_by,reviewed_at,
                  review_reason,decision_source FROM CallEvaluations WHERE evaluation_id=?""",
        (evaluation_id,),
    ).fetchone()
    audit = conn.execute(
        "SELECT previous_result,new_result,reviewer,notes,decision_source FROM EvaluationReviews"
    ).fetchone()
    conn.close()
    assert result["final_result"] == decision
    assert row["qa_score"] == row["automated_score"] == 89
    assert row["automated_result"] == "PASS"
    assert row["final_result"] == row["overall_status"] == decision
    assert (row["review_required"], row["reviewed"], row["review_status"]) == (0, 1, "reviewed")
    assert row["reviewed_by"] == "admin" and row["reviewed_at"] and row["review_reason"]
    assert row["decision_source"] == "manual"
    assert tuple(audit) == ("REVIEW_REQUIRED", decision, "admin", "Verified transcript evidence", "manual")


def test_review_note_and_decision_are_validated(tmp_path, monkeypatch):
    conn, evaluation_id = review_database(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="at least three"):
        db.submit_review(conn, evaluation_id, "admin", "PASS", "")
    with pytest.raises(ValueError, match="PASS or FAIL"):
        db.submit_review(conn, evaluation_id, "admin", "APPROVED", "A reason")
    conn.close()


def test_unauthenticated_and_unauthorized_reviewers_are_rejected(monkeypatch):
    monkeypatch.setattr(api, "QA_SESSION_SECRET", "secret")
    with pytest.raises(HTTPException) as missing:
        api.require_reviewer("")
    assert missing.value.status_code == 401
    monkeypatch.setattr(api, "verify_session_token", lambda *_: "viewer")
    monkeypatch.setattr(api, "can_review", lambda *_: False)
    with pytest.raises(HTTPException) as forbidden:
        api.require_reviewer("signed")
    assert forbidden.value.status_code == 403


def test_double_submission_is_idempotent(tmp_path, monkeypatch):
    conn, evaluation_id = review_database(tmp_path, monkeypatch)
    first = db.submit_review(conn, evaluation_id, "admin", "PASS", "Evidence confirmed")
    second = db.submit_review(conn, evaluation_id, "admin", "PASS", "Evidence confirmed")
    count = conn.execute("SELECT COUNT(*) FROM EvaluationReviews").fetchone()[0]
    conn.close()
    assert first["status"] == "recorded"
    assert second["status"] == "already_recorded"
    assert count == 1


def test_audit_failure_rolls_back_decision(tmp_path, monkeypatch):
    conn, evaluation_id = review_database(tmp_path, monkeypatch)
    conn.execute("""CREATE TRIGGER reject_review BEFORE INSERT ON EvaluationReviews
                    BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END""")
    conn.commit()
    with pytest.raises(Exception, match="audit unavailable"):
        db.submit_review(conn, evaluation_id, "admin", "PASS", "Evidence confirmed")
    row = conn.execute(
        "SELECT final_result,review_required,decision_source FROM CallEvaluations WHERE evaluation_id=?",
        (evaluation_id,),
    ).fetchone()
    conn.close()
    assert tuple(row) == ("REVIEW_REQUIRED", 1, "automatic")


def test_non_xfer_cannot_receive_manual_qa_result(tmp_path, monkeypatch):
    conn, evaluation_id = review_database(tmp_path, monkeypatch, disposition="XFERNA")
    with pytest.raises(ValueError, match="eligible XFER"):
        db.submit_review(conn, evaluation_id, "admin", "PASS", "Evidence confirmed")
    assert conn.execute("SELECT COUNT(*) FROM EvaluationReviews").fetchone()[0] == 0
    conn.close()


def test_regrading_preserves_manual_result_and_updates_automated_audit(tmp_path, monkeypatch):
    conn, evaluation_id = review_database(tmp_path, monkeypatch)
    db.submit_review(conn, evaluation_id, "admin", "FAIL", "Manual evidence decision")
    db.save_evaluation(conn, "call-review", {"call_group_id": "group-review"}, "Updated", {
        "score": 95, "program": "VA", "loan_type": "VA", "overall_status": "PASS",
    })
    row = conn.execute(
        "SELECT qa_score,automated_score,automated_result,final_result,overall_status,decision_source "
        "FROM CallEvaluations WHERE evaluation_id=?", (evaluation_id,),
    ).fetchone()
    conn.close()
    assert tuple(row) == (95, 95, "PASS", "FAIL", "FAIL", "manual")
