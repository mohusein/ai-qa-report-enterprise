import copy
import pytest
from evidence_timestamps import validate_criterion_evidence


def turns():
    common = dict(ingestion_id=7, recording_id="r", speaker_role_reviewed=True)
    return [
        dict(common, text="About how much credit card debt do you", start=80, end=85,
             speaker="Agent", speaker_id="a", speaker_role="agent"),
        dict(common, text="15 ,000?", start=88, end=89,
             speaker="Customer", speaker_id="c", speaker_role="homeowner"),
        dict(common, text="15,000. 15,000.", start=90, end=91,
             speaker="Agent", speaker_id="a", speaker_role="agent"),
    ]


def validate(quote="15 ,000?", segments=None, **extra):
    return validate_criterion_evidence(dict(criterion_id="amount", status="pass",
        evidence=[dict(excerpt=quote, **extra)]), turns() if segments is None else segments, 200)


@pytest.mark.parametrize("quote", ["15 ,000?", "15,000", "15000", "$15,000."])
def test_customer_amount_preserves_original_text_bounds_and_reviewed_question(quote):
    source = turns()
    before = copy.deepcopy(source)
    result, error = validate(quote, source)
    assert error is None
    evidence = result["evidence"][0]
    assert evidence["excerpt"] == "15 ,000?"
    assert evidence["speaker_role"] == "homeowner"
    assert (evidence["start_seconds"], evidence["end_seconds"]) == (88, 89)
    assert evidence["amount_context"][0]["excerpt"] == source[0]["text"]
    replay, error = validate_criterion_evidence(result, source, 200)
    assert error is None and replay["evidence"] == result["evidence"]
    assert source == before


def test_agent_repetition_is_agent_evidence_with_customer_context():
    result, error = validate("15,000. 15,000.")
    assert error is None
    evidence = result["evidence"][0]
    assert evidence["speaker_role"] == "agent"
    assert [e["speaker_role"] for e in evidence["amount_context"]] == ["agent", "homeowner"]
    assert evidence["start_seconds"] == 90
    assert validate_criterion_evidence(result, turns(), 200)[1] is None


@pytest.mark.parametrize("quote", [
    "1500", "150000", "15,00", "15,0000", "15 000", "15.000", "15k",
    "15,000 percent", "-15,000", "about 15,000", "15,000 to 20,000",
    "15,000 + 1,000", "15000.00", "15,000. 20,000.",
])
def test_value_qualifier_units_and_arithmetic_changes_are_not_formatting(quote):
    assert validate(quote)[1] == "excerpt_mismatch"


@pytest.mark.parametrize("index,change", [
    (0, {"text": "How much time do you have?"}),
    (0, {"text": "Your credit card debt is"}),
    (0, {"speaker_role_reviewed": False}),
    (1, {"speaker_role_reviewed": False}),
    (1, {"speaker_role": "unknown"}),
    (1, {"speaker_role": "banker"}),
    (1, {"speaker_id": "a"}),
    (1, {"recording_id": "another"}),
    (1, {"start": 84}),
    (1, {"start": 110, "end": 111}),
    (1, {"start": 88, "end": 88}),
    (1, {"end": 210}),
    (1, {"text": "About 15 ,000?"}),
])
def test_amount_requires_reviewed_source_question_and_complete_unqualified_reply(index, change):
    source = turns()
    source[index].update(change)
    assert validate(segments=source)[1] == "excerpt_mismatch"


def test_unreviewed_or_different_agent_cannot_echo_amount():
    for change in ({"speaker_role_reviewed": False}, {"speaker_role": "banker"},
                   {"speaker_id": "different-agent"},
                   {"recording_id": "other"}, {"text": "20,000. 20,000."}):
        source = turns()
        source[2].update(change)
        assert validate("15,000. 15,000.", source)[1] == "excerpt_mismatch"


def test_repeated_customer_amount_requires_explicit_valid_turn_reference():
    source = turns()
    source += [dict(t, start=t["start"] + 50, end=t["end"] + 50) for t in turns()]
    assert validate(segments=source)[1] == "excerpt_mismatch"
    assert validate(segments=source, amount_turn_index=1)[1] is None
    for index in (-1, True, 1.0, "1", 0, 2, 99):
        assert validate(segments=source, amount_turn_index=index)[1] == "excerpt_mismatch"


def test_incompatible_or_missing_review_context_cannot_be_supplied_by_model():
    source = turns()
    del source[1]["speaker_role_reviewed"]
    assert validate(segments=source, speaker_role_reviewed=True)[1] == "excerpt_mismatch"
    assert validate(amount_turn_index=1, turn_index=1)[1] == "excerpt_mismatch"
    for t in source:
        t.update(ingestion_id=None, recording_id=None)
    assert validate(segments=source)[1] == "excerpt_mismatch"


def test_invalid_intervening_turn_is_not_filtered_into_a_new_question_reply_pair():
    source = turns()
    source.insert(1, dict(source[1], start=86, end=86, text="unresolved"))
    assert validate(segments=source)[1] == "excerpt_mismatch"
