import copy
import json
import pytest
from evidence_timestamps import validate_criterion_evidence, locate_excerpt
from program_calibration import validate_debt_branch_answers, _prompt
from calibration_profiles.debt import PROFILE


def turns():
    return [
        dict(start=1, end=5, text="Are you currently enrolled in a debt relief program?",
             speaker="Agent", speaker_id="a", speaker_role="agent",
             ingestion_id=5, recording_id="r", speaker_role_reviewed=True),
        dict(start=6, end=7, text="No.", speaker="Customer", speaker_id="c",
             speaker_role="homeowner", ingestion_id=5, recording_id="r",
             speaker_role_reviewed=True),
        dict(start=8, end=11, text="Do you have another loan?", speaker="Agent",
             speaker_id="a", speaker_role="agent", ingestion_id=5,
             recording_id="r", speaker_role_reviewed=True),
        dict(start=12, end=13, text="No.", speaker="Customer", speaker_id="c",
             speaker_role="homeowner", ingestion_id=5, recording_id="r",
             speaker_role_reviewed=True),
    ]


def entry():
    return dict(excerpt="No.", turn_index=1, question_turn_index=0,
                question_excerpt=turns()[0]["text"])


def validate(e=None, segments=None):
    return validate_criterion_evidence(dict(criterion_id="test", status="pass",
        evidence=[e or entry()]), segments or turns(), 60)


def test_repeated_short_reply_is_bound_to_reviewed_question_and_revalidates():
    assert not locate_excerpt("No.", turns(), 60)
    result, error = validate()
    assert error is None
    evidence = result["evidence"][0]
    assert evidence["start_seconds"] == 6
    assert evidence["speaker_role"] == "homeowner"
    assert evidence["question_context"]["start_seconds"] == 1
    assert evidence["question_excerpt"] == turns()[0]["text"]
    replay, error = validate(evidence)
    assert error is None and replay["evidence"] == result["evidence"]


@pytest.mark.parametrize("change", [
    {"turn_index": True}, {"turn_index": 3}, {"turn_index": -1},
    {"turn_index": 1.0}, {"turn_index": "1"},
    {"question_turn_index": 2}, {"question_excerpt": "A fabricated question?"},
    {"excerpt": "Yes."}, {"question_turn_index": None},
])
def test_invalid_model_anchors_never_fall_back(change):
    result, error = validate({**entry(), **change})
    assert error == "excerpt_mismatch"
    assert result["status"] == "review_required" and not result["evidence"]


@pytest.mark.parametrize("index,change", [
    (0, {"speaker_role_reviewed": False}), (1, {"speaker_role_reviewed": False}),
    (1, {"speaker_role_reviewed": "true"}),
    (1, {"speaker_role": "unknown"}), (1, {"speaker_role": "banker"}),
    (0, {"speaker_role": "homeowner"}), (1, {"speaker_id": "a"}),
    (1, {"recording_id": "other"}), (1, {"ingestion_id": 6}),
    (1, {"start": 4}), (1, {"start": 22, "end": 23}),
    (1, {"start": 6, "end": 6}), (1, {"end": 90}),
    (0, {"start": float("nan")}), (1, {"end": float("inf")}),
    (1, {"text": "No, but I used to be."}),
    (0, {"text": "A statement without a question."}),
])
def test_untrusted_roles_bad_timing_cross_recording_and_fragments_rejected(index, change):
    segments = turns()
    segments[index].update(change)
    result, error = validate(segments=segments)
    if set(change) <= {"start", "end"}:
        assert error is None and result["evidence_verified"]
        assert result["timestamp_verified"] is False
    else:
        assert error == "excerpt_mismatch" and not result["evidence_verified"]


def test_model_cannot_supply_review_authority_or_select_unknown_turn():
    segments = turns()
    del segments[1]["speaker_role_reviewed"]
    result, error = validate({**entry(), "speaker_role_reviewed": True}, segments)
    assert error == "excerpt_mismatch"


def test_reply_without_source_identity_cannot_be_bound():
    segments = turns()
    for turn in segments:
        turn.update(recording_id=None, ingestion_id=None)
    assert validate(segments=segments)[1] == "excerpt_mismatch"


def test_turn_reference_cannot_hide_a_qualifier_or_rewrite_an_amount():
    segments = turns()
    segments[1]["text"] = "No, not currently."
    assert validate(segments=segments)[1] == "excerpt_mismatch"
    segments[1]["text"] = "15 ,000?"
    assert validate({**entry(), "excerpt": "15,000"}, segments)[1] == "excerpt_mismatch"


def test_branch_answers_use_same_validation_and_preserve_unknowns():
    raw = {"current_enrollment": {"value": "no", "evidence": [entry()]}}
    answer = validate_debt_branch_answers(raw, turns(), 60)
    assert answer["current_enrollment"]["value"] == "no"
    assert answer["payment_status"]["value"] == "unknown"
    raw["current_enrollment"]["evidence"][0]["excerpt"] = "Yes."
    assert validate_debt_branch_answers(raw, turns(), 60)["current_enrollment"]["value"] == "unknown"


def test_existing_question_reply_quotes_bind_without_model_indexes():
    supplied = dict(criterion_id="test", status="pass", evidence=[
        {"excerpt": turns()[0]["text"]}, {"excerpt": "No."}])
    result, error = validate_criterion_evidence(supplied, turns(), 60)
    assert error is None
    assert result["evidence"][1]["turn_index"] == 1
    assert result["evidence"][1]["question_turn_index"] == 0
    replay, error = validate_criterion_evidence(result, turns(), 60)
    assert error is None and replay["evidence"] == result["evidence"]


def test_repeated_question_and_nonadjacent_reply_never_bind():
    supplied = dict(status="pass", evidence=[{"excerpt": turns()[0]["text"]},
                                             {"excerpt": "No."}])
    segments = turns()
    segments[2]["text"] = segments[0]["text"]
    assert validate_criterion_evidence(supplied, segments, 60)[1] == "excerpt_mismatch"
    segments = turns()
    segments[1]["text"] = "Yes."
    assert validate_criterion_evidence(supplied, segments, 60)[1] == "excerpt_mismatch"


def test_prompt_assigns_input_indexes_and_does_not_mutate_segments():
    segments = turns()
    segments[1]["turn_index"] = 999
    before = copy.deepcopy(segments)
    prompt = _prompt(PROFILE, " ".join(t["text"] for t in segments),
                     {"timestamp_segments": segments}, "FULL_CALL")
    block = prompt.split("\n<timestamped_segments>\n")[1].split("</timestamped_segments>")[0]
    assert [t["turn_index"] for t in json.loads(block)] == [0, 1, 2, 3]
    assert segments == before

def test_self_indexed_question_and_customer_reply_validate_branch():
    question = dict(excerpt=turns()[0]['text'], turn_index=0,
                    question_turn_index=0, question_excerpt=turns()[0]['text'])
    item = dict(status='pass', evidence=[question, entry()])
    result, error = validate_criterion_evidence(item, turns(), 60)
    assert error is None
    assert [e['speaker_role'] for e in result['evidence']] == ['agent', 'homeowner']
    assert result['evidence'][0]['evidence_match_method'] == 'reviewed_question_turn'
    assert validate_criterion_evidence(result, turns(), 60)[1] is None
    answers = validate_debt_branch_answers({'current_enrollment': {
        'value': 'no', 'evidence': [question, entry()]}}, turns(), 60)
    assert answers['current_enrollment']['value'] == 'no'


@pytest.mark.parametrize('change', [
    {'turn_index': True}, {'question_turn_index': False},
    {'turn_index': 2}, {'excerpt': 'No.'},
    {'question_excerpt': 'An invented question?'},
])
def test_self_indexed_question_rejects_invalid_anchors(change):
    question = dict(excerpt=turns()[0]['text'], turn_index=0,
                    question_turn_index=0, question_excerpt=turns()[0]['text'])
    question.update(change)
    assert validate_criterion_evidence(dict(status='pass', evidence=[question]), turns(), 60)[1]


@pytest.mark.parametrize('index,change', [
    (0, {'speaker_role_reviewed': False}), (1, {'speaker_role_reviewed': False}),
    (1, {'recording_id': 'other'}), (1, {'speaker_id': 'a'}),
    (1, {'speaker_role': 'unknown'}), (1, {'start': 22, 'end': 23}),
])
def test_question_anchor_preserves_reviewed_exchange_safeguards(index, change):
    source = turns(); source[index].update(change)
    question = dict(excerpt=source[0]['text'], turn_index=0,
                    question_turn_index=0, question_excerpt=source[0]['text'])
    result, error = validate_criterion_evidence(dict(status='pass', evidence=[question]), source, 60)
    if set(change) <= {'start', 'end'}:
        assert error is None and result['timestamp_verified'] is False
    else:
        assert error == 'excerpt_mismatch'
