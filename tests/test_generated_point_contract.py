import pytest
import jsonschema
from calibration_profiles import PROFILES
from grading_contract import response_format


@pytest.mark.parametrize('program', list(PROFILES))
def test_generated_credit_is_bounded_by_each_exact_criterion(program):
    profile = PROFILES[program]
    schema = response_format(profile)['json_schema']['schema']['properties']['criteria']['items']
    for criterion in profile.criteria:
        row = dict(criterion_id=criterion.criterion_id, status='pass',
                   points_earned=criterion.points, evidence=[], rationale='schema fixture')
        jsonschema.validate(row, schema)
        for invalid in (-1, criterion.points + 1, True):
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate({**row, 'points_earned': invalid}, schema)
        jsonschema.validate({**row, 'status': 'review_required', 'points_earned': None}, schema)
        if criterion.points >= 1:
            jsonschema.validate({**row, 'points_earned': 1}, schema)
