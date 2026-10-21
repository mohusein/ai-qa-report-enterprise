import copy
import pytest
from metadata_speaker_roles import map_metadata_roles


def sample(opening='Jordan here, consumer relief group recorded line.'):
    turns = [
        dict(speaker='a', start=0, end=4, text=opening),
        dict(speaker='b', start=5, end=6, text='Hello.'),
        dict(speaker='a', start=10, end=14, text='Let me bring my specialists online.'),
        dict(speaker='b', start=20, end=23, text='Hi, this is Morgan. How can I help you?'),
    ]
    return turns, dict(agent_name='Example, Jordan', agent_username='synthetic',
                       agent_correlation_status='RESOLVED', transfer_status='XFER')


def test_compact_intro_preserves_customer_before_handoff_and_withholds_reused_cluster():
    turns, metadata = sample()
    before = copy.deepcopy(turns)
    rows, audit = map_metadata_roles(turns, metadata, {})
    assert turns == before
    assert rows[0]['speaker_role'] == 'agent'
    assert rows[1]['speaker_role'] == 'homeowner'
    assert rows[3]['speaker_role'] == 'unknown'
    assert audit['identity_collisions'] and audit['status'] == 'partial'
    assert all(t['speaker_role'] != 'banker' for t in rows)


@pytest.mark.parametrize('opening', [
    'You said Jordan here, recorded line.',
    'Alex here, consumer relief group recorded line.',
    'Jordan here, hello.',
])
def test_compact_intro_does_not_accept_reported_wrong_or_unqualified_names(opening):
    turns, metadata = sample(opening)
    rows, audit = map_metadata_roles(turns, metadata, {})
    assert not audit['roles']
    assert all(t['speaker_role'] == 'unknown' for t in rows)


def test_compact_intro_requires_resolved_source_account():
    turns, metadata = sample()
    metadata['agent_correlation_status'] = 'PENDING'
    assert not map_metadata_roles(turns, metadata, {})[1]['roles']


def test_reported_staff_greeting_does_not_trigger_direct_identity_collision():
    turns, metadata = sample('My name is Jordan.')
    turns[-1]['text'] = 'She said this is Morgan. How can I help you?'
    assert not map_metadata_roles(turns, metadata, {})[1]['identity_collisions']
