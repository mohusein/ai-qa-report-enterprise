import hashlib
import inspect
import subprocess
from pathlib import Path

import db
import engine
import non_idr_service as service


RUBRIC_SHA256 = "CBC0CD54046D213FCD6502D0A9F73DEA1A53B4163D7EADDEEEEF69076C881038"
IDR_SOURCE_HASHES = {
    "calibration_eligibility": "0A2E5C7A1D98E7F53C26168CDC80D56B07046BC18732844590B0F5CB67CB1B52",
    "standard_transfer_scoring": "8F2B6E32C07947A7894744F1E4FB03B3A556DA4E4477788298ED52C2EE55B428",
    "QAEngine.evaluate_call": "F183739A85E96FC0EDDEA31C476B32FB4C1DFA88F7A34FEDF90F06E012DFCAB3",
}


def test_idr_engine_and_rubric_files_remain_unchanged():
    root = Path(__file__).resolve().parents[1]
    committed_rubric = subprocess.check_output(
        ["git", "show", "HEAD:rubric.py"],
        cwd=root,
    )
    assert hashlib.sha256(committed_rubric).hexdigest().upper() == RUBRIC_SHA256
    protected = (
        engine.calibration_eligibility,
        engine.standard_transfer_scoring,
        engine.QAEngine.evaluate_call,
    )
    for function in protected:
        digest = hashlib.sha256(inspect.getsource(function).encode()).hexdigest().upper()
        assert digest == IDR_SOURCE_HASHES[function.__qualname__]


def test_classifier_is_never_called_for_idr(monkeypatch):
    monkeypatch.setattr(service, "ENABLE_NON_IDR_SCRIPT_CLASSIFICATION", True)
    monkeypatch.setattr(
        service, "classify_non_idr",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("classifier called")),
    )
    monkeypatch.setattr(
        service, "detect_non_idr_call_end",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("hangup detector called")),
    )
    monkeypatch.setattr(
        service, "determine_non_idr_outcome",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("outcome detector called")),
    )
    result = service.run_non_idr_shadow(
        None, evaluation_id=1, call_group_id="idr-1", transcript="Iconic",
        metadata={}, official_result={
            "loan_type": "IDR", "grading_track": "iconic_calibration",
            "calibration_eligible": True, "score": 80,
        },
    )
    assert result is None


def test_existing_idr_result_is_not_modified():
    official = {
        "loan_type": "IDR", "grading_track": "iconic_calibration",
        "calibration_eligible": True, "score": 77, "criteria": [{"key": "empathy"}],
    }
    snapshot = repr(official)
    assert service.is_existing_idr_result(official) is True
    assert repr(official) == snapshot


def test_duplicate_shadow_save_creates_one_result(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "shadow.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(
        conn, "group-1", {"call_group_id": "group-1"}, "Transcript",
        {"score": 70, "loan_type": "VA", "rubric_version": "official"},
    )
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_group_id='group-1'"
    ).fetchone()[0]
    classification = {
        "detected_program": "VA", "primary_program": "VA",
        "program_confidence": 0.9, "classification_status": "confirmed",
        "classification_method": "weighted_complete_transcript",
        "classification_evidence": ["US Home Advisors"],
        "transition_detected": False,
    }
    grading = {"score": 80, "script_version": "VA-2026-05-26", "criteria": []}
    db.save_non_idr_shadow(conn, evaluation_id, "group-1", classification, grading, 70)
    db.save_non_idr_shadow(conn, evaluation_id, "group-1", classification, grading, 70)
    assert conn.execute("SELECT COUNT(*) FROM NonIDRScriptEvaluations").fetchone()[0] == 1
    conn.close()


def test_shadow_mode_does_not_change_official_grade(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "official.db")
    monkeypatch.setattr(service, "ENABLE_NON_IDR_SCRIPT_CLASSIFICATION", True)
    monkeypatch.setattr(service, "NON_IDR_SCRIPT_CLASSIFICATION_MODE", "shadow")
    monkeypatch.setattr(service, "classify_non_idr", lambda *args, **kwargs: {
        "detected_program": "DEBT", "primary_program": "DEBT",
        "program_confidence": 0.95, "classification_status": "confirmed",
        "classification_method": "weighted_complete_transcript",
        "classification_evidence": ["America's Resource Center"],
        "transition_detected": False,
    })
    monkeypatch.setattr(service, "grade_non_idr_script", lambda *args: {
        "score": 20, "script_version": "DEBT-2025-12-18", "criteria": [],
    })
    db.init_db()
    conn = db.get_connection()
    official = {
        "score": 88, "loan_type": "Debt", "grading_track": "standard_transfer",
        "calibration_eligible": False, "rubric_version": "official",
    }
    db.save_evaluation(
        conn, "group-1", {"call_group_id": "group-1"}, "Transcript", official,
    )
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_group_id='group-1'"
    ).fetchone()[0]
    service.run_non_idr_shadow(
        conn, evaluation_id=evaluation_id, call_group_id="group-1",
        transcript="Transcript", metadata={}, official_result=official,
    )
    assert conn.execute(
        "SELECT qa_score FROM CallEvaluations WHERE evaluation_id=?", (evaluation_id,)
    ).fetchone()[0] == 88
    comparison = conn.execute(
        "SELECT official_score, shadow_score, qa_outcome, gradable "
        "FROM NonIDRScriptEvaluations"
    ).fetchone()
    assert tuple(comparison) == (88, None, "NOT_GRADABLE", 0)
    conn.close()


def test_outcome_override_requires_reason_and_reviewer(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "outcome-override.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(
        conn, "group-1", {"call_group_id": "group-1"}, "Transcript",
        {"score": 70, "loan_type": "VA", "rubric_version": "official"},
    )
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_group_id='group-1'"
    ).fetchone()[0]
    classification = {
        "detected_program": "VA", "primary_program": "VA",
        "program_confidence": 0.9, "classification_status": "confirmed",
        "classification_method": "test", "classification_evidence": [],
        "transition_detected": False,
    }
    db.save_non_idr_shadow(conn, evaluation_id, "group-1", classification, None, 70)
    try:
        db.override_non_idr_outcome(
            conn, "group-1", "NOT_GRADABLE", "WRONG_NUMBER", "", "Supervisor"
        )
        assert False, "Missing reason should fail"
    except ValueError:
        pass
    db.override_non_idr_outcome(
        conn, "group-1", "NOT_GRADABLE", "WRONG_NUMBER",
        "Customer confirmed wrong number", "Supervisor",
    )
    row = conn.execute(
        "SELECT qa_outcome, non_gradable_reason, gradable, "
        "outcome_manual_override, outcome_reviewed_by "
        "FROM NonIDRScriptEvaluations"
    ).fetchone()
    assert tuple(row) == ("NOT_GRADABLE", "WRONG_NUMBER", 0, 1, "Supervisor")
    conn.close()


def test_manual_override_requires_identity_and_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "override.db")
    db.init_db()
    conn = db.get_connection()
    db.save_evaluation(
        conn, "group-1", {"call_group_id": "group-1"}, "Transcript",
        {"score": 70, "loan_type": "VA", "rubric_version": "official"},
    )
    evaluation_id = conn.execute(
        "SELECT evaluation_id FROM CallEvaluations WHERE call_group_id='group-1'"
    ).fetchone()[0]
    classification = {
        "detected_program": "VA", "primary_program": "VA",
        "program_confidence": 0.7, "classification_status": "provisional",
        "classification_method": "weighted_complete_transcript",
        "classification_evidence": [], "transition_detected": False,
    }
    db.save_non_idr_shadow(conn, evaluation_id, "group-1", classification, None, 70)
    try:
        db.override_non_idr_classification(conn, "group-1", "MAGVA", "", "Reviewer")
        assert False, "Missing reason should fail"
    except ValueError:
        pass
    db.override_non_idr_classification(
        conn, "group-1", "MAGNOLIA", "Verified Magnolia introduction", "Supervisor"
    )
    row = conn.execute(
        "SELECT primary_program, manual_override, reviewed_by FROM NonIDRScriptEvaluations"
    ).fetchone()
    assert tuple(row) == ("MAGNOLIA", 1, "Supervisor")
    conn.close()
