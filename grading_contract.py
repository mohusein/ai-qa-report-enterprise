"""Provider output shape and bounded, independently validated evidence repair."""


def response_format(profile):
    nullable_int = {'type': ['integer', 'null']}
    nullable_text = {'type': ['string', 'null']}
    evidence = {'type': 'object', 'additionalProperties': False, 'properties': {
        'excerpt': {'type': 'string'}, 'segment_index': nullable_int,
        'turn_index': nullable_int, 'question_turn_index': nullable_int,
        'question_excerpt': nullable_text,
    }, 'required': ['excerpt', 'segment_index', 'turn_index', 'question_turn_index', 'question_excerpt']}
    # Strict structured outputs must express the mutually exclusive anchor modes.
    # Requiring every field without this constraint encourages conflicting indexes.
    ordinary = {**evidence, 'properties': {**evidence['properties'],
        'turn_index': {'type': 'null'}, 'question_turn_index': {'type': 'null'},
        'question_excerpt': {'type': 'null'}}}
    reviewed = {**evidence, 'properties': {**evidence['properties'],
        'segment_index': {'type': 'null'}, 'turn_index': {'type': 'integer'},
        'question_turn_index': {'type': 'integer'}, 'question_excerpt': {'type': 'string'}}}
    evidence = {'anyOf': [ordinary, reviewed]}
    def answer(values):
        return {'type': 'object', 'additionalProperties': False, 'properties': {
            'value': {'type': 'string', 'enum': values + ['unknown']},
            'evidence': {'type': 'array', 'items': evidence}, 'rationale': {'type': 'string'}},
            'required': ['value', 'evidence', 'rationale']}
    branches = {'current_enrollment': answer(['yes', 'no']),
                'comparison_interest': answer(['yes', 'no']),
                'payment_status': answer(['current', 'behind'])} if profile.program == 'DEBT' else {}
    schema = {'type': 'object', 'additionalProperties': False, 'properties': {
        'summary': {'type': 'string'},
        'branch_answers': {'type': 'object', 'additionalProperties': False,
                           'properties': branches, 'required': list(branches)},
        'criteria': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
            'properties': {'criterion_id': {'type': 'string', 'enum': [c.criterion_id for c in profile.criteria]},
                           'status': {'type': 'string', 'enum': ['pass', 'fail', 'not_applicable', 'review_required']},
                           'points_earned': {'type': ['number', 'null']},
                           'evidence': {'type': 'array', 'items': evidence},
                           'rationale': {'type': 'string'}},
            'required': ['criterion_id', 'status', 'points_earned', 'evidence', 'rationale']}}},
        'required': ['summary', 'branch_answers', 'criteria']}
    return {'type': 'json_schema', 'json_schema': {'name': 'calibration_grade', 'strict': True, 'schema': schema}}
