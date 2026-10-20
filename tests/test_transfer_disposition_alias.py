import pytest
from program_calibration import classify_call_type


@pytest.mark.parametrize('field', ['transfer_status', 'call_status'])
def test_completed_transfer_aliases_outrank_callback_contingency(field):
    assert classify_call_type('Please call me back if disconnected.', {field: ' xfer '}, {}) == 'COMPLETE_CALL'


@pytest.mark.parametrize('status', ['XFRENA', 'SALE', 'CALLBACK', ''])
def test_unanswered_or_unrelated_status_is_not_a_completed_transfer(status):
    assert classify_call_type('Please call me back later.', {'call_status': status}, {}) == 'CALLBACK_REQUEST'


def test_transfer_alias_never_overrides_incomplete_recording():
    assert classify_call_type('Please call me back later.', {'call_status': 'XFER', 'recording_incomplete': True}, {}) == 'INCOMPLETE_RECORDING'
