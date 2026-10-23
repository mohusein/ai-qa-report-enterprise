import pytest
from program_calibration import validate_debt_branch_answers


def check(field, question, reply, value, role='customer'):
    turns = [dict(text=question, speaker_role='agent', speaker_id='agent', ingestion_id=2, recording_id='r'),
             dict(text=reply, speaker_role=role, speaker_id='customer', ingestion_id=2, recording_id='r')]
    answer = {'value': value, 'evidence': [{'segment_index': i, 'excerpt': t['text']}
                                         for i, t in enumerate(turns)]}
    return validate_debt_branch_answers({field: answer}, turns, None)[field]


@pytest.mark.parametrize('question,reply,value', [
    ("You're currently making your minimum payments on your progressive card?", 'Yeah.', 'current'),
    ('Are you making minimum payments?', 'Yes.', 'current'),
    ('Are you behind on your payments?', 'Yes.', 'behind'),
    ('Are you behind on your payments?', 'No.', 'current'),
])
def test_single_state_payment_question_has_a_definite_reply(question, reply, value):
    answer = check('payment_status', question, reply, value)
    assert answer['value'] == value
    assert answer['validation_status'] == 'verified'


@pytest.mark.parametrize('question,reply,value', [
    ('Are you making minimum payments or are you behind?', 'Yes.', 'current'),
    ('Are you making minimum payments?', 'No.', 'behind'),
    ('Are you not behind on your payments?', 'Yes.', 'current'),
    ('Are you making minimum payments?', 'Maybe.', 'current'),
    ('Are you paying your income taxes?', 'Yes.', 'current'),
    ('Do you think making minimum payments is a good idea?', 'Yes.', 'current'),
    ('Are you considering making minimum payments?', 'Yes.', 'current'),
])
def test_ambiguous_negative_and_unrelated_payment_answers_stay_unknown(question, reply, value):
    assert check('payment_status', question, reply, value)['value'] == 'unknown'


@pytest.mark.parametrize('role', ['agent', 'unknown', 'specialist'])
def test_payment_confirmation_cannot_invent_a_customer(role):
    assert check('payment_status', 'Are you making minimum payments?', 'Yes.', 'current', role)['value'] == 'unknown'


def test_working_with_a_debt_program_is_an_enrollment_question():
    assert check('current_enrollment', 'Are you currently working with anybody on debt relief?', 'No.', 'no')['value'] == 'no'


def test_working_with_a_debt_collector_is_not_program_enrollment():
    assert check('current_enrollment', 'Are you working with a debt collector?', 'Yes.', 'yes')['value'] == 'unknown'


@pytest.mark.parametrize('reply', [
    'All my payments are up to date.',
    "I'm I'm taking my payments, all my payments are up to date.",
    'My payments are current.',
])
def test_explicit_first_person_payment_declaration_remains_customer_proof(reply):
    assert check('payment_status', 'Are you making minimum payments or are you behind?', reply, 'current')['value'] == 'current'


@pytest.mark.parametrize('reply', [
    'All your payments are up to date.',
    'All my payments are up to date?',
    'I think all my payments are up to date.',
    'All my payments are up to date but I am behind on another account.',
])
def test_payment_echo_question_uncertainty_and_qualification_remain_unproven(reply):
    assert check('payment_status', 'Are you making minimum payments or are you behind?', reply, 'current')['value'] == 'unknown'
