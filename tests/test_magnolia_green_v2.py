import json
from types import SimpleNamespace
import pytest

from calibration_profiles import PROFILES
import program_calibration as grading
from calibration_routing import select_calibration


def response(*, fail=None, fail_evidence=""):
    criteria = [{"criterion_id": c.criterion_id,
                 "status": "fail" if c.criterion_id == fail else "pass",
                 "evidence": fail_evidence if c.criterion_id == fail else "complete connected customer conversation",
                 "rationale": "test"} for c in PROFILES["MAGNOLIA"].criteria]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps({"criteria": criteria, "summary": "Magnolia test"})))])


def setup(monkeypatch, transcript, *, fail=None, fail_evidence="", disposition="XFER"):
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **_: response(fail=fail, fail_evidence=fail_evidence))))
    monkeypatch.setattr(grading, "get_openai_client", lambda: client)
    monkeypatch.setattr(grading, "detect_call_end", lambda *_: {"call_end_reason": "COMPLETED", "hangup_party": None})
    return {"database_program": "MAGNOLIA", "source_dialer": "vicidial_green",
            "campaign_id": "MOR", "transfer_status": disposition, "duration": 300,
            "timestamp_segments": [{"start": 0, "end": 300, "speaker": "UNKNOWN",
                                    "speaker_role": "agent", "speaker_id": "test-agent", "ingestion_id": 7,
                                    "text": transcript}]}


def test_green_mor_routes_exclusively_to_magnolia():
    route = select_calibration({"vicidial_system": "vicidial_green", "campaign_id": "MOR"})
    assert route["selected_calibration"] == "MAGNOLIA"


def test_xfrena_missing_live_banker_is_not_a_failure(monkeypatch):
    transcript = "complete connected customer conversation no banker answered specialist will call within 24 to 48 hours"
    result = grading.grade_program_call(transcript, setup(
        monkeypatch, transcript, fail="MAG-XFER-HANDOFF", disposition="XFRENA"))
    handoff = next(x for x in result["criteria"] if x["criterion_id"] == "MAG-XFER-HANDOFF")
    assert handoff["status"] == "not_applicable"
    assert result["overall_status"] == "PASS"


@pytest.mark.parametrize("claim", ["you are qualified", "you are approved", "this will benefit you"])
def test_unsupported_compliance_failure_requires_evidence_not_phrase_matching(monkeypatch, claim):
    transcript = "complete connected customer conversation " + claim
    result = grading.grade_program_call(transcript, setup(monkeypatch, transcript, fail="MAG-COMPLIANCE-LANGUAGE"))
    assert result["score"] is None
    assert result["approved_auto_fail"] is False
    assert result["overall_status"] == "REVIEW_REQUIRED"
    failure = next(x for x in result["review_flags"] if x["criterion_id"] == "MAG-COMPLIANCE-LANGUAGE")
    assert not failure["evidence_verified"]


def test_conditional_could_benefit_language_passes(monkeypatch):
    transcript = "complete connected customer conversation this could benefit you"
    result = grading.grade_program_call(transcript, setup(monkeypatch, transcript))
    assert result["overall_status"] == "PASS"


def test_each_transfer_path_has_one_hundred_available_points():
    profile = PROFILES["MAGNOLIA"]
    common = sum(c.points for c in profile.criteria if not c.conditional)
    objection = next(c.points for c in profile.criteria if c.criterion_id == "MAG-OBJECTION-HANDLING")
    xfer = common + objection + next(c.points for c in profile.criteria if c.criterion_id == "MAG-XFER-HANDOFF")
    xfrena = common + objection + next(c.points for c in profile.criteria if c.criterion_id == "MAG-XFRENA-ATTEMPT")
    assert xfer == xfrena == 100


def test_number_pattern_does_not_override_unsupported_model_failure(monkeypatch):
    transcript = "complete connected customer conversation my number is 833 800 1440"
    result = grading.grade_program_call(transcript, setup(
        monkeypatch, transcript, fail="MAG-CALLBACK-NUMBER"))
    callback = next(x for x in result["criteria"] if x["criterion_id"] == "MAG-CALLBACK-NUMBER")
    assert callback["status"] == "review_required"
    assert result["score"] is None


def test_fha_path_does_not_require_va_disability(monkeypatch):
    transcript = "complete connected customer conversation this is an FHA mortgage"
    result = grading.grade_program_call(transcript, setup(monkeypatch, transcript))
    assert result["overall_status"] == "PASS"
    assert result["program"] == "MAGNOLIA"


def test_missing_segment_text_is_technical_review_not_agent_failure(monkeypatch):
    monkeypatch.setattr(grading, "get_openai_client", lambda: pytest.fail("model must not grade blank segments"))
    result = grading.grade_program_call("fallback transcript", {
        "database_program": "MAGNOLIA", "source_dialer": "vicidial_green",
        "transcript_segment_text_missing": True,
    })
    assert result["overall_status"] == "REVIEW_REQUIRED"
    assert result["processing_error"] == "TRANSCRIPT_SEGMENT_TEXT_MISSING"



@pytest.mark.parametrize("claim", ["you are qualified", "you are approved", "this will benefit you"])
def test_evidence_backed_compliance_failure_retains_approved_auto_fail(monkeypatch, claim):
    transcript = "complete connected customer conversation " + claim
    result = grading.grade_program_call(transcript, setup(
        monkeypatch, transcript, fail="MAG-COMPLIANCE-LANGUAGE", fail_evidence=claim,
    ))
    assert result["score"] > 50
    assert result["approved_auto_fail"] is True
    assert result["overall_status"] == "FAIL"
    failure = next(c for c in result["critical_failures"] if c["criterion_id"] == "MAG-COMPLIANCE-LANGUAGE")
    assert failure["evidence_verified"] is True
    assert failure["evidence_timestamp"] == 0
