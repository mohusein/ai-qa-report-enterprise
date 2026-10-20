from program_classifier import classify_program


def test_calibration_hint_is_reliable_program_metadata():
    result = classify_program("Ambiguous transcript", {"calibration_hint": "VA"})
    assert result["primary_program"] == "VA"
    assert result["classification_method"] == "reliable_metadata"


def test_clear_debt_call_selects_debt():
    result = classify_program(
        "This is Consumer Relief Group on a recorded line regarding a debt relief program for Arizona residents. "
        "You can save 40 to 50 percent and become debt free within 24 to 48 months. "
        "How much credit card debt and unsecured loan debt do you have? Are you making minimum payments?"
    )
    assert result["primary_program"] == "DEBT"
    assert result["program_confidence"] >= 0.85


def test_type_29_metadata_selects_debt():
    result = classify_program("Ambiguous transcript", {"source_program": "type 29"})
    assert result["primary_program"] == "DEBT"
    assert result["classification_method"] == "reliable_metadata"


def test_src_and_type_metadata_select_consumer_relief_group_debt():
    result = classify_program("Ambiguous transcript", {"src": "DEBT", "type": "29"})
    assert result["primary_program"] == "DEBT"
    assert result["classification_method"] == "reliable_metadata"


def test_clear_va_call_selects_va():
    result = classify_program(
        "This is US Home Advisors. We help homeowners maximize their benefits. "
        "What type of loan are you in? Is this your primary residence? "
        "Have you made 12 payments? Are you interested in an equity disbursement?"
    )
    assert result["primary_program"] == "VA"
    assert result["program_confidence"] >= 0.85


def test_clear_magva_call_selects_magva():
    result = classify_program(
        "This is Magnolia Bank. Is that a VA, FHA or Conventional loan? "
        "Did you or your spouse serve in the military and did service result in disability? "
        "You made 6 payments and our callback is 1-833-800-1440. "
        "Is the loan balance above $100,000?"
    )
    assert result["primary_program"] == "MAGNOLIA"
    assert result["program_confidence"] >= 0.85


def test_magva_debt_transition_remains_magva():
    result = classify_program(
        "This is Magnolia Bank. You made 6 payments. Call 1-833-800-1440. "
        "Your credit score is 550, which could potentially hold you back. "
        "We do have a debt relief program. Do you have $10,000 or more in credit card debt?"
    )
    assert result["primary_program"] == "MAGNOLIA"
    assert result["transition_detected"] is True


def test_shared_va_magva_questions_do_not_force_a_classification():
    result = classify_program(
        "Are you a veteran? What is your loan balance, home value, employment status, "
        "and do you have late payments?"
    )
    assert result["detected_program"] == "UNKNOWN_SCRIPT"
    assert result["classification_status"] == "manual_review"


def test_low_confidence_is_unknown_and_unknown_program():
    result = classify_program("Hello, I am calling to discuss some options with you.")
    assert result["detected_program"] == "UNKNOWN_SCRIPT"
    assert result["primary_program"] == "UNKNOWN_SCRIPT"


def test_reliable_metadata_is_used_first():
    result = classify_program("Ambiguous transcript", {"database_program": "Magnolia"})
    assert result["primary_program"] == "MAGNOLIA"
    assert result["classification_method"] == "reliable_metadata"
    assert result["program_confidence"] == 0.99
