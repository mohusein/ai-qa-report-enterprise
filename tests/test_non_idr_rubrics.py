from non_idr_rubrics import score_script


def test_partial_continues_to_count_as_pass():
    transcript = "Agent: This is US Home Advisors on a recorded line."
    result = score_script("VA", [{
        "key": "intro", "status": "partial",
        "evidence": "This is US Home Advisors on a recorded line.",
    }], transcript)
    intro = next(item for item in result["criteria"] if item["key"] == "intro")
    assert intro["status"] == "pass"
    assert intro["evidence_verified"] is True


def test_conditional_question_can_be_not_applicable():
    result = score_script("MAGVA", [{
        "key": "disability", "status": "not_applicable",
        "evidence": "", "rationale": "Neither client nor spouse served.",
    }], "Client: Neither of us served in the military.")
    disability = next(item for item in result["criteria"] if item["key"] == "disability")
    assert disability["status"] == "not_applicable"


def test_early_customer_answer_can_satisfy_later_criterion():
    transcript = "Client: My current credit score is about 720. Agent: Thank you."
    result = score_script("VA", [{
        "key": "credit", "status": "pass",
        "evidence": "My current credit score is about 720.",
    }], transcript)
    credit = next(item for item in result["criteria"] if item["key"] == "credit")
    assert credit["status"] == "pass"


def test_unclear_audio_does_not_automatically_fail():
    result = score_script("DEBT", [{
        "key": "income", "status": "unclear_audio", "evidence": "",
    }], "[unintelligible audio]")
    income = next(item for item in result["criteria"] if item["key"] == "income")
    assert income["status"] == "not_applicable"
