import pytest
from evidence_timestamps import validate_criterion_evidence


def validate(question, reply='I am', **changes):
    source = [dict(text=question, speaker_role='agent', speaker_id='a', ingestion_id=7, recording_id='r'),
              dict(text=reply, speaker_role='customer', speaker_id='c', ingestion_id=7, recording_id='r')]
    source[1].update(changes)
    evidence = [{'excerpt': turn['text'], 'segment_index': i} for i, turn in enumerate(source)]
    return validate_criterion_evidence({'criterion_id': 'DEBT_STATE_VERIFIED', 'status': 'pass',
                                        'evidence': evidence}, source, None)


def test_exact_unpunctuated_confirmation_retains_customer_context():
    item, error = validate("okay how much credit you're still in Florida correct")
    assert error is None
    assert item['evidence'][1]['evidence_match_method'] == 'source_question_reply'
    assert item['evidence'][1]['question_context']['excerpt'].endswith('correct')
    assert item['evidence'][1]['excerpt'] == 'I am'
    assert item['timestamp_verified'] is False


@pytest.mark.parametrize('changes', [
    {'speaker_role': 'unknown'}, {'speaker_role': 'agent'}, {'speaker_id': 'a'},
    {'ingestion_id': 9}, {'recording_id': 'other'}])
def test_confirmation_tag_never_waives_role_or_source_checks(changes):
    item, error = validate("you're still living in Florida correct", **changes)
    assert error is not None or not any(q.get('evidence_match_method') == 'source_question_reply'
                                       for q in item['evidence'])


@pytest.mark.parametrize('question', [
    'you are absolutely right', 'all right', 'The customer is in Florida',
    "you're still in Florida", 'your state information is correct'])
def test_statement_and_generic_acknowledgment_are_not_confirmation_questions(question):
    item, error = validate(question)
    # Indexed short turns remain displayable; location does not establish
    # that an acknowledgement answers a confirmation question.
    assert error is not None or item['status'] == 'review_required'
    assert not any(q.get('evidence_match_method') == 'source_question_reply'
                   for q in item['evidence'])
