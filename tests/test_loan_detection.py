import pytest

from engine import QAEngine, category_for_loan_type
from file_parser import parse_filename


@pytest.mark.parametrize(("text", "expected"), [
    ("Customer is a veteran asking about a VA mortgage.", "VA"),
    ("Caller needs credit card debt consolidation.", "Debt"),
    ("Customer wants to refinance their home loan.", "Mortgage"),
    ("Thank you for calling Magnolia Bank.", "Magnolia"),
    ("This is Iconic Debt Relief, also known as IDR.", "IDR"),
    ("General greeting with no loan details.", "Unknown"),
])
def test_detect_loan_type(text, expected):
    assert QAEngine().detect_loan_type(text)["loan_type"] == expected


def test_transfer_hint():
    result = QAEngine().detect_loan_type("The call is vague.", {"transfer_ext": "Debt_Relief"})
    assert result["loan_type"] == "Debt"


def test_dialer_filename_hint():
    filename = "20260615-120636_2012298_7576049254_VA_V6151206220002012298_tpenninger-all.mp3"
    parsed = parse_filename(filename)
    assert parsed["loan_hint"] == "VA"
    assert parsed["record_id"] == "2012298"
    assert parsed["source_call_id"] == "V6151206220002012298"
    assert parsed["agent_username"] == "tpenninger"
    assert parsed["recording_scope"] == "all"
    assert parsed["call_started_at"] == "2026-06-15T12:06:36"
    assert QAEngine().detect_loan_type("No type spoken.", parsed)["loan_type"] == "VA"


@pytest.mark.parametrize(("loan_type", "category"), [
    ("VA", "US Home Advisors"),
    ("Magnolia", "Magnolia Bank"),
    ("Debt", "Iconic Debt Relief"),
])
def test_company_category_mapping(loan_type, category):
    assert category_for_loan_type(loan_type) == category


def test_http_archive_filename():
    parsed = parse_filename("20260625-145132_3183298916-all.mp3")
    assert parsed["call_date"] == "2026-06-25"
    assert parsed["call_started_at"] == "2026-06-25T14:51:32"
    assert parsed["lead_phone"] == "3183298916"
    assert parsed["source_call_id"] == "20260625-145132_3183298916-all"
