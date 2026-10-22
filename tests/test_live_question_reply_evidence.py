"""Live (not manually reviewed) transcripts must retain locatable replies."""
import copy

import pytest

from evidence_timestamps import validate_criterion_evidence


def turns():
    return [
        dict(start_seconds=68.1, end_seconds=74.0,
             text="Do you have any unsecured loans?", speaker_id="staff",
             speaker_role="agent", speaker_label="Agent", ingestion_id=7, recording_id="r"),
        dict(start_seconds=75.0, end_seconds=75.5, text="No.", speaker_id="caller",
             speaker_role="homeowner", speaker_label="Customer", ingestion_id=7, recording_id="r"),
        dict(start_seconds=88.0, end_seconds=91.5,
             text="And you do have an income, correct?", speaker_id="staff",
             speaker_role="agent", speaker_label="Agent", ingestion_id=7, recording_id="r"),
        dict(start_seconds=92.0, end_seconds=92.5, text="Yeah.", speaker_id="caller",
             speaker_role="homeowner", speaker_label="Customer", ingestion_id=7, recording_id="r"),
        dict(start_seconds=100.0, end_seconds=100.5, text="No.", speaker_id="caller",
             speaker_role="homeowner", speaker_label="Customer", ingestion_id=7, recording_id="r"),
    ]


def item(source, combined=False, indexed=False):
    evidence = []
    for index in (0, 2):
        if combined:
            evidence.append(dict(excerpt=source[index]["text"] + " " + source[index + 1]["text"]))
        else:
            for i in (index, index + 1):
                quote = dict(excerpt=source[i]["text"])
                if indexed:
                    quote["segment_index"] = i
                evidence.append(quote)
    return dict(criterion_id="DEBT_DISQUALIFICATION_ACCURACY", status="pass", evidence=evidence)


@pytest.mark.parametrize("combined,indexed", [(False, False), (False, True), (True, False)])
def test_live_whole_reply_binds_to_supplied_question_and_revalidates(combined, indexed):
    source = turns()
    before = copy.deepcopy(source)
    result, error = validate_criterion_evidence(item(source, combined, indexed), source, 120)
    assert error is None
    assert [q["start_seconds"] for q in result["evidence"]] == [68.1, 75, 88, 92]
    assert [q["speaker_role"] for q in result["evidence"]] == ["agent", "homeowner", "agent", "homeowner"]
    assert result["evidence"][1]["question_context"]["start_seconds"] == 68.1
    assert "speaker_role_reviewed" not in result["evidence"][1]
    replay, error = validate_criterion_evidence(result, source, 120)
    assert error is None and replay["evidence"] == result["evidence"]
    assert source == before


@pytest.mark.parametrize("change", [
    {"speaker_role": "unknown"}, {"speaker_role": "banker"},
    {"speaker_id": "staff"}, {"speaker_id": ""}, {"recording_id": "other"},
    {"start_seconds": 73}, {"start_seconds": 90, "end_seconds": 91},
    {"end_seconds": 140}, {"text": "No, but I applied for one."},
])
def test_live_binding_rejects_unresolved_identity_wrong_source_time_and_qualifiers(change):
    source = turns()
    supplied = item(source)
    source[1].update(change)
    result, error = validate_criterion_evidence(supplied, source, 120)
    assert error == "excerpt_mismatch" and result["status"] == "review_required"
    assert result["original_evidence"] == supplied["evidence"]
    assert result["pre_validation_status"] == "pass"
    assert result["evidence_validation_details"]["failed_excerpt_index"] == 1


def test_bare_reply_and_invalid_indexes_cannot_select_a_different_occurrence():
    source = turns()
    assert validate_criterion_evidence(dict(status="pass", evidence=[dict(excerpt="No.")]), source, 120)[1]
    for index in (True, -1, 4):
        supplied = item(source, indexed=True)
        supplied["evidence"][1]["segment_index"] = index
        assert validate_criterion_evidence(supplied, source, 120)[1]


def test_duplicate_unindexed_questions_and_invalid_intervening_turn_stay_unresolved():
    source = turns()
    supplied = item(source)
    source[2]["text"] = source[0]["text"]
    assert validate_criterion_evidence(supplied, source, 120)[1]
    source = turns()
    source.insert(1, dict(source[1], end_seconds=75, start_seconds=75, text="unclear"))
    assert validate_criterion_evidence(supplied, source, 120)[1]


def test_combined_quote_does_not_choose_between_duplicate_exchanges_by_role():
    source = turns()
    supplied = dict(status="pass", evidence=[dict(excerpt=source[0]["text"] + " " + source[1]["text"])])
    source.extend([dict(source[0], start_seconds=105, end_seconds=110),
                   dict(source[1], start_seconds=111, end_seconds=112, speaker_role="unknown")])
    assert validate_criterion_evidence(supplied, source, 120)[1]


def test_contextual_role_hypothesis_cannot_authorize_unknown_source_role():
    source = turns()
    source[1].update(speaker_role="unknown", contextual_role={"role": "homeowner"})
    assert validate_criterion_evidence(item(source), source, 120)[1]


@pytest.mark.parametrize("declared,expected", [("no", "no"), ("yes", "unknown")])
def test_located_live_branch_reply_must_support_declared_value(declared, expected):
    from program_calibration import validate_debt_branch_answers
    source = turns()
    source[0]["text"] = "Are you currently enrolled in a debt relief program?"
    supplied = dict(value=declared, evidence=[dict(excerpt=source[i]["text"], segment_index=i)
                                            for i in (0, 1)])
    answer = validate_debt_branch_answers({"current_enrollment": supplied}, source, 120)
    assert answer["current_enrollment"]["value"] == expected


def test_complete_short_agent_greeting_is_locatable_without_assigning_customer_credit():
    source = turns()
    source[0]["text"] = "Hello Alex"
    supplied = dict(status="pass", evidence=[dict(excerpt="Hello Alex", segment_index=0)])
    value, error = validate_criterion_evidence(supplied, source, 120)
    assert error is None and value["evidence"][0]["speaker_role"] == "agent"
    supplied["evidence"][0]["excerpt"] = "Alex"
    assert validate_criterion_evidence(supplied, source, 120)[1]
    supplied["evidence"][0]["excerpt"] = "Hello Alex"
    source[0]["speaker_role"] = "unknown"
    assert validate_criterion_evidence(supplied, source, 120)[1]


@pytest.mark.parametrize("include_question", [True, False])
def test_grading_pipeline_does_not_withhold_score_for_locatable_live_answers(monkeypatch, include_question):
    import json
    import program_calibration as calibration
    from calibration_profiles.debt import PROFILE
    from test_program_calibrations import response_for, metadata, install_response

    # Stub model decisions: this checks validation/scoring integration, not
    # whether a model would reach these decisions for a real recording.
    response = response_for(PROFILE)
    body = json.loads(response.choices[0].message.content)
    source = turns()
    for criterion in body["criteria"]:
        if criterion["criterion_id"] in {"DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_DISQUALIFICATION_ACCURACY"}:
            criterion["evidence"] = [dict(excerpt=source[i]["text"], segment_index=i + 1)
                                     for i in ([0, 1] if include_question else [1])]
        elif criterion["criterion_id"] == "DEBT_INCOME":
            criterion["evidence"] = [dict(excerpt=source[i]["text"], segment_index=i + 1)
                                     for i in ([2, 3] if include_question else [3])]
    response.choices[0].message.content = json.dumps(body)
    install_response(monkeypatch, response)
    context = metadata("DEBT")
    context["timestamp_segments"].extend(source)
    result = calibration.grade_program_call(
        " ".join(s["text"] for s in context["timestamp_segments"]), context)
    if include_question:
        assert result["overall_status"] == "PASS" and result["score"] == 100
        for criterion in result["criteria"]:
            if criterion["criterion_id"] in {"DEBT_UNSECURED_LOAN_AMOUNT", "DEBT_INCOME", "DEBT_DISQUALIFICATION_ACCURACY"}:
                assert criterion["status"] == "pass" and criterion["evidence_verified"] is True
    else:
        assert result["overall_status"] == "PASS" and result["score"] == 100


def test_indexed_whole_reply_derives_actual_question_without_copying_it():
    source = turns()
    supplied = dict(status="pass", evidence=[dict(excerpt="Yeah.", segment_index=3)])
    result, error = validate_criterion_evidence(supplied, source, 120)
    assert error is None and result["evidence"][0]["start_seconds"] == 92
    assert result["evidence"][0]["question_context"]["excerpt"] == source[2]["text"]
    assert result["evidence"][0]["question_context"]["segment_index"] == 2
    assert validate_criterion_evidence(result, source, 120)[1] is None


@pytest.mark.parametrize("change", [
    {"speaker_role": "unknown"}, {"speaker_id": "staff"}, {"recording_id": "other"},
    {"start_seconds": 73}, {"start_seconds": 90, "end_seconds": 91},
    {"text": "No, but I applied for one."},
])
def test_indexed_reply_keeps_source_identity_timing_and_whole_answer_guards(change):
    source = turns()
    source[1].update(change)
    value, error = validate_criterion_evidence(
        dict(status="pass", evidence=[dict(excerpt="No.", segment_index=1)]), source, 120)
    assert error and value["status"] == "review_required"


def test_prompt_supplies_each_authoritative_criterion_weight():
    from program_calibration import _prompt
    from calibration_profiles.debt import PROFILE
    source = turns()
    prompt = _prompt(PROFILE, " ".join(s["text"] for s in source),
                     {"timestamp_segments": source}, "COMPLETE_CALL")
    for criterion in PROFILE.criteria:
        section = prompt.split(f"- {criterion.criterion_id} [", 1)[1].split("\n- ", 1)[0]
        assert f"  Points: {criterion.points}\n" in section
