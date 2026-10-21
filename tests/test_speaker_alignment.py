import copy
import pytest
from speaker_alignment import coalesce_numeric_tokens


def sample(first='15', following=',000.', start=89.9, boundary=89.9, end=90.04):
    return {'segments': [{'words': [
        {'word': first, 'start': start, 'end': start, 'probability': .35},
        {'word': following, 'start': boundary, 'end': end, 'probability': .93}]}]}


def test_point_numeric_token_uses_measured_continuation_without_mutation():
    data = sample()
    before = copy.deepcopy(data)
    words = coalesce_numeric_tokens(data)['segments'][0]['words']
    assert data == before
    assert words == [{'word': '15,000.', 'start': 89.9, 'end': 90.04, 'probability': .35}]
    assert coalesce_numeric_tokens(coalesce_numeric_tokens(data)) == coalesce_numeric_tokens(data)


@pytest.mark.parametrize('changes', [
    {'first': 'hello'}, {'following': 'customer'}, {'boundary': 90},
    {'end': 89.9}, {'start': -1}, {'end': float('inf')},
])
def test_uncertain_boundaries_are_not_fabricated(changes):
    data = sample(**changes)
    assert coalesce_numeric_tokens(data) == data


def test_never_joins_across_segments():
    data = sample()
    words = data['segments'][0]['words']
    data['segments'] = [{'words': [word]} for word in words]
    assert coalesce_numeric_tokens(data) == data
