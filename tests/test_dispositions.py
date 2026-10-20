import pytest

from dispositions import normalize_disposition


@pytest.mark.parametrize(("raw", "canonical"), [
    ("FM", "FAX"), ("AFAX", "FAX"),
    ("NDNC", "DNC"), ("DNC", "DNC"),
    ("NHL", "NO_HOME_LOAN"), ("NL", "NO_HOME_LOAN"),
    ("XFER", "TRANSFERRED"), ("XFERNA", "TRANSFER_NO_PICKUP"),
    ("HH", "HANGUP_ON_TRANSFER"), ("LB", "LANGUAGE_BARRIER"),
    ("UM", "UNMATCHED_LEAD"), ("WRI", "WRONG_INFORMATION"),
    ("DL", "DUPLICATE_LEAD"), ("UQSH", "UNQUALIFIED_SELLING_HOME"),
])
def test_known_aliases(raw, canonical):
    result = normalize_disposition(raw, "vicidial_green")
    assert result.raw_code == raw
    assert result.canonical_code == canonical
    assert result.resolution_status == "RESOLVED"


def test_no_debt_and_no_income_remain_distinct():
    assert normalize_disposition("ND").canonical_code == "NO_DEBT"
    assert normalize_disposition("NOI").canonical_code == "NO_INCOME"


def test_only_xfer_is_qa_eligible():
    assert normalize_disposition("XFER").qa_eligible is True
    assert normalize_disposition("XFERNA").qa_eligible is False
    assert normalize_disposition("HH").qa_eligible is False


def test_blue_per_dialer_alias():
    assert normalize_disposition("WI", "vicidial_blue").canonical_code == "WRONG_INFORMATION"
    assert normalize_disposition("WI", "vicidial_red").resolution_status == "UNMAPPED"


def test_missing_is_unresolved_and_unknown_is_unmapped():
    assert normalize_disposition(None).canonical_code == "DISPOSITION_UNRESOLVED"
    assert normalize_disposition("NEWCODE").resolution_status == "UNMAPPED"
