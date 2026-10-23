"""Provider output shape and bounded, independently validated evidence repair."""


def response_format(profile):
    nullable_int = {'type': ['integer', 'null']}
    # Ordinary source locations and reviewed exchanges are disjoint contracts.
    # Requiring every nullable index in one object encouraged ambiguous anchors.
    evidence = {'anyOf': [
        {'type': 'object', 'additionalProperties': False, 'properties': {
            'excerpt': {'type': 'string'}, 'segment_index': nullable_int,
        }, 'required': ['excerpt', 'segment_index']},
        {'type': 'object', 'additionalProperties': False, 'properties': {
            'excerpt': {'type': 'string'}, 'turn_index': {'type': 'integer'},
            'question_turn_index': {'type': 'integer'},
            'question_excerpt': {'type': 'string'},
        }, 'required': ['excerpt', 'turn_index', 'question_turn_index', 'question_excerpt']},
    ]}
    def answer(values):
        return {'type': 'object', 'additionalProperties': False, 'properties': {
            'value': {'type': 'string', 'enum': values + ['unknown']},
            'evidence': {'type': 'array', 'items': evidence}, 'rationale': {'type': 'string'}},
            'required': ['value', 'evidence', 'rationale']}
    branches = {'current_enrollment': answer(['yes', 'no']),
                'comparison_interest': answer(['yes', 'no']),
                'payment_status': answer(['current', 'behind'])} if profile.program == 'DEBT' else {}
    criterion_shapes = []
    for criterion in profile.criteria:
        criterion_shapes.append({'type': 'object', 'additionalProperties': False,
            'properties': {
                'criterion_id': {'type': 'string', 'enum': [criterion.criterion_id]},
                'status': {'type': 'string', 'enum': ['pass', 'fail', 'not_applicable', 'review_required']},
                'points_earned': {'type': ['number', 'null'], 'minimum': 0, 'maximum': criterion.points},
                'evidence': {'type': 'array', 'items': evidence},
                'rationale': {'type': 'string'}},
            'required': ['criterion_id', 'status', 'points_earned', 'evidence', 'rationale']})
    schema = {'type': 'object', 'additionalProperties': False, 'properties': {
        'summary': {'type': 'string'},
        'branch_answers': {'type': 'object', 'additionalProperties': False,
                           'properties': branches, 'required': list(branches)},
        'criteria': {'type': 'array', 'items': {'anyOf': criterion_shapes}}},
        'required': ['summary', 'branch_answers', 'criteria']}
    return {'type': 'json_schema', 'json_schema': {'name': 'calibration_grade', 'strict': True, 'schema': schema}}
