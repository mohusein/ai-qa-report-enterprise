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
    result, error = validate(segments=source)
    if set(change) <= {"start", "end"}:
        assert error is None and result["timestamp_verified"] is False
    else:
        assert error == "excerpt_mismatch"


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

def test_indexed_numeric_reply_uses_reviewed_debt_context_and_preserves_source():
    result, error = validate(turn_index=1, question_turn_index=0,
                             question_excerpt=turns()[0]['text'])
    assert error is None
    evidence = result['evidence'][0]
    assert evidence['evidence_match_method'] == 'reviewed_debt_amount_turn'
    assert evidence['amount_turn_index'] == 1
    assert evidence['excerpt'] == turns()[1]['text']
    assert evidence['speaker_role'] == 'homeowner'
    assert validate_criterion_evidence(result, turns(), 200)[1] is None


@pytest.mark.parametrize('change', [
    {'turn_index': 2}, {'turn_index': True}, {'turn_index': '1'},
    {'question_turn_index': True}, {'question_turn_index': -1},
    {'question_turn_index': 1}, {'question_excerpt': 'How much do you earn?'},
    {'excerpt': '150000'}, {'excerpt': 'about 15,000'},
])
def test_indexed_amount_does_not_discard_invalid_model_anchors(change):
    evidence = dict(excerpt='15 ,000?', turn_index=1, question_turn_index=0,
                    question_excerpt=turns()[0]['text'])
    evidence.update(change)
    assert validate_criterion_evidence(dict(status='pass', evidence=[evidence]), turns(), 200)[1]


@pytest.mark.parametrize('index,change', [
    (0, {'speaker_role_reviewed': False}), (1, {'speaker_role_reviewed': False}),
    (1, {'recording_id': 'other'}), (1, {'speaker_role': 'agent'}),
    (1, {'speaker_role': 'unknown'}), (1, {'speaker_id': 'a'}),
    (1, {'start': 84}), (1, {'start': 110, 'end': 111}),
    (1, {'text': 'About 15 ,000?'}),
])
def test_indexed_amount_preserves_source_role_timing_and_qualifier_checks(index, change):
    source = turns(); source[index].update(change)
    result, error = validate(segments=source, turn_index=1, question_turn_index=0,
                             question_excerpt=source[0]['text'])
    if set(change) <= {'start', 'end'}:
        assert error is None and result['timestamp_verified'] is False
    else:
        assert error == 'excerpt_mismatch'

def leadin_exchange():
    source = turns()
    source.insert(0, dict(source[0], text='all', start=78, end=80))
    evidence = [{'excerpt': 'all'}, {'excerpt': source[1]['text']},
                dict(excerpt=source[2]['text'], turn_index=2,
                     question_turn_index=1, question_excerpt=source[1]['text'])]
    return source, dict(status='pass', evidence=evidence)


def test_fragmented_agent_leadin_requires_following_indexed_reviewed_exchange():
    source, item = leadin_exchange()
    result, error = validate_criterion_evidence(item, source, 200)
    assert error is None
    assert result['evidence'][0]['excerpt'] == 'all'
    assert result['evidence'][0]['start_seconds'] == 78
    assert result['evidence'][0]['speaker_role'] == 'agent'
    assert validate_criterion_evidence(result, source, 200)[1] is None
    # A matching word on another turn does not change the anchored source turn.
    source.append(dict(source[0], start=120, end=121))
    assert validate_criterion_evidence(item, source, 200)[1] is None


@pytest.mark.parametrize('change', [
    {'speaker_role_reviewed': False}, {'speaker_role': 'homeowner'},
    {'speaker_id': 'other'}, {'recording_id': 'other'},
    {'start': 79, 'end': 81}, {'text': 'all, except one'},
])
def test_fragmented_leadin_preserves_whole_turn_role_source_and_timing(change):
    source, item = leadin_exchange(); source[0].update(change)
    result, error = validate_criterion_evidence(item, source, 200)
    if set(change) <= {'start', 'end'}:
        assert error is None and result['timestamp_verified'] is False
    else:
        assert error == 'excerpt_mismatch'


def test_fragmented_leadin_cannot_bind_without_indexed_numeric_reply():
    source, item = leadin_exchange()
    item['evidence'][2] = {'excerpt': source[2]['text']}
    assert validate_criterion_evidence(item, source, 200)[1]
    source, item = leadin_exchange()
    item['evidence'][1]['excerpt'] = 'An invented question'
    assert validate_criterion_evidence(item, source, 200)[1]
